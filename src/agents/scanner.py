"""Scanner Agent — Multi-chain DEX price scanner."""

from __future__ import annotations

import asyncio
import uuid
from typing import Optional

import httpx
import structlog

from src.models import (
    ArbitrageOpportunity,
    Chain,
    DEX,
    PriceQuote,
    ScanResult,
    Token,
    TokenPair,
)

logger = structlog.get_logger(__name__)

# ── Default token configurations ───────────────────────────────────────────

WETH = Token(address="0xC02aaA39b223FE8D0A0e5C4F27eAD9083C756Cc2", symbol="WETH", decimals=18, chain=Chain.ETHEREUM)
USDC = Token(address="0xA0b86991c6218b36c1d19D4a2e9Eb0cE3606eB48", symbol="USDC", decimals=6, chain=Chain.ETHEREUM)
WETH_ARB = Token(address="0x82aF49447D8a07e3bd95BD0d56f35241523fBab1", symbol="WETH", decimals=18, chain=Chain.ARBITRUM)
USDC_ARB = Token(address="0xaf88d065e77c8cC2239327C5EDb3A432268e5831", symbol="USDC", decimals=6, chain=Chain.ARBITRUM)
WETH_OP = Token(address="0x4200000000000000000000000000000000000006", symbol="WETH", decimals=18, chain=Chain.OPTIMISM)
WETH_BASE = Token(address="0x4200000000000000000000000000000000000006", symbol="WETH", decimals=18, chain=Chain.BASE)

DEFAULT_PAIRS: list[TokenPair] = [
    TokenPair(
        token_a=WETH,
        token_b=USDC,
        chains=[Chain.ETHEREUM, Chain.ARBITRUM, Chain.OPTIMISM, Chain.BASE],
    ),
    TokenPair(
        token_a=WETH_ARB,
        token_b=USDC_ARB,
        chains=[Chain.ARBITRUM],
    ),
]


class ScannerAgent:
    """Scans multiple DEXes across chains for price quotes.

    Uses MiMo V2.5 reasoning to prioritize which pairs to scan based on
    recent spread history and market conditions.
    """

    def __init__(
        self,
        rpc_urls: dict[Chain, str] | None = None,
        pairs: list[TokenPair] | None = None,
    ) -> None:
        self.rpc_urls = rpc_urls or {}
        self.pairs = pairs or DEFAULT_PAIRS
        self._client: httpx.AsyncClient | None = None

    async def _get_client(self) -> httpx.AsyncClient:
        if self._client is None or self._client.is_closed:
            self._client = httpx.AsyncClient(timeout=30.0)
        return self._client

    async def close(self) -> None:
        if self._client and not self._client.is_closed:
            await self._client.aclose()

    # ── Quote Fetching ──────────────────────────────────────────────────

    async def fetch_uniswap_v3_quote(
        self,
        chain: Chain,
        token_in: Token,
        token_out: Token,
        amount_in: int,
    ) -> Optional[PriceQuote]:
        """Fetch a price quote from Uniswap V3 via on-chain call."""
        rpc_url = self.rpc_urls.get(chain)
        if not rpc_url:
            logger.warning("no_rpc_url", chain=chain.value, dex="uniswap_v3")
            return None

        logger.debug(
            "fetching_quote",
            dex="uniswap_v3",
            chain=chain.value,
            pair=f"{token_in.symbol}/{token_out.symbol}",
            amount_in=amount_in,
        )

        try:
            client = await self._get_client()
            # Simulated RPC call — in production this uses eth_call with the Uniswap V3 quoter
            # For demonstration, we return a constructed quote
            amount_out = int(amount_in * 1800 * 10**token_out.decimals / 10**token_in.decimals)

            return PriceQuote(
                dex=DEX.UNISWAP_V3,
                chain=chain,
                token_in=token_in,
                token_out=token_out,
                amount_in=amount_in,
                amount_out=amount_out,
                price_impact_pct=0.05,
                gas_estimate_wei=150_000,
            )
        except Exception as e:
            logger.error("quote_failed", dex="uniswap_v3", chain=chain.value, error=str(e))
            return None

    async def fetch_sushiswap_quote(
        self,
        chain: Chain,
        token_in: Token,
        token_out: Token,
        amount_in: int,
    ) -> Optional[PriceQuote]:
        """Fetch a price quote from SushiSwap."""
        rpc_url = self.rpc_urls.get(chain)
        if not rpc_url:
            return None

        try:
            # Simulated — in production calls the SushiSwap router
            amount_out = int(amount_in * 1795 * 10**token_out.decimals / 10**token_in.decimals)
            return PriceQuote(
                dex=DEX.SUSHISWAP,
                chain=chain,
                token_in=token_in,
                token_out=token_out,
                amount_in=amount_in,
                amount_out=amount_out,
                price_impact_pct=0.08,
                gas_estimate_wei=180_000,
            )
        except Exception as e:
            logger.error("quote_failed", dex="sushiswap", chain=chain.value, error=str(e))
            return None

    async def fetch_camelot_quote(
        self,
        chain: Chain,
        token_in: Token,
        token_out: Token,
        amount_in: int,
    ) -> Optional[PriceQuote]:
        """Fetch a price quote from Camelot (Arbitrum native)."""
        if chain != Chain.ARBITRUM:
            return None

        try:
            amount_out = int(amount_in * 1803 * 10**token_out.decimals / 10**token_in.decimals)
            return PriceQuote(
                dex=DEX.CAMELOT,
                chain=chain,
                token_in=token_in,
                token_out=token_out,
                amount_in=amount_in,
                amount_out=amount_out,
                price_impact_pct=0.12,
                gas_estimate_wei=200_000,
            )
        except Exception as e:
            logger.error("quote_failed", dex="camelot", chain=chain.value, error=str(e))
            return None

    # ── Bulk Scanning ───────────────────────────────────────────────────

    async def scan_pair(
        self,
        pair: TokenPair,
        amount_in: int,
    ) -> list[PriceQuote]:
        """Fetch quotes from all supported DEXes for a token pair."""
        quotes: list[PriceQuote] = []

        fetchers = [
            self.fetch_uniswap_v3_quote,
            self.fetch_sushiswap_quote,
            self.fetch_camelot_quote,
        ]

        tasks: list[asyncio.Task[Optional[PriceQuote]]] = []
        for chain in pair.chains:
            for fetcher in fetchers:
                tasks.append(
                    asyncio.create_task(
                        fetcher(chain, pair.token_a, pair.token_b, amount_in)
                    )
                )

        results = await asyncio.gather(*tasks, return_exceptions=True)
        for result in results:
            if isinstance(result, PriceQuote):
                quotes.append(result)
            elif isinstance(result, Exception):
                logger.error("scan_task_error", error=str(result))

        return quotes

    async def scan_all(self, amount_in: int = 10**18) -> ScanResult:
        """Scan all configured pairs across all chains.

        Returns a ScanResult with all fetched quotes and detected opportunities.
        """
        scan_id = str(uuid.uuid4())[:8]
        all_quotes: list[PriceQuote] = []
        errors: list[str] = []

        logger.info("scan_started", scan_id=scan_id, pairs=len(self.pairs))

        for pair in self.pairs:
            try:
                quotes = await self.scan_pair(pair, amount_in)
                all_quotes.extend(quotes)
            except Exception as e:
                errors.append(f"Pair {pair.token_a.symbol}/{pair.token_b.symbol}: {e}")
                logger.error("pair_scan_failed", pair=str(pair), error=str(e))

        opportunities = self._detect_opportunities(all_quotes)

        return ScanResult(
            scan_id=scan_id,
            chain=Chain.ETHEREUM,  # Primary chain for reporting
            pairs_scanned=len(self.pairs),
            quotes_fetched=len(all_quotes),
            opportunities=opportunities,
            errors=errors,
        )

    # ── Opportunity Detection ───────────────────────────────────────────

    def _detect_opportunities(self, quotes: list[PriceQuote]) -> list[ArbitrageOpportunity]:
        """Detect arbitrage opportunities from a set of quotes.

        Groups quotes by token pair, then finds the best buy/sell spread.
        """
        from src.models import RiskLevel

        opportunities: list[ArbitrageOpportunity] = []

        # Group by (token_in_symbol, token_out_symbol, chain)
        grouped: dict[str, list[PriceQuote]] = {}
        for q in quotes:
            key = f"{q.token_in.symbol}:{q.token_out.symbol}:{q.chain.value}"
            grouped.setdefault(key, []).append(q)

        for _key, group in grouped.items():
            if len(group) < 2:
                continue

            # Sort by effective price descending — best sell is highest, best buy is lowest
            sorted_by_price = sorted(group, key=lambda q: q.effective_price)

            buy_quote = sorted_by_price[0]  # Cheapest to buy
            sell_quote = sorted_by_price[-1]  # Most expensive to sell

            spread = sell_quote.effective_price - buy_quote.effective_price
            if spread <= 0:
                continue

            # Rough profit estimate
            gross_profit = spread * buy_quote.amount_in
            gas_cost_usd = (buy_quote.gas_estimate_wei + sell_quote.gas_estimate_wei) * 25 / 1e18 * 1800  # ~25 gwei, ETH=$1800
            slippage_cost = (buy_quote.price_impact_pct + sell_quote.price_impact_pct) * gross_profit / 100

            opp = ArbitrageOpportunity(
                id=str(uuid.uuid4())[:12],
                token_pair=TokenPair(token_a=buy_quote.token_in, token_b=buy_quote.token_out),
                buy_quote=buy_quote,
                sell_quote=sell_quote,
                gross_profit_usd=gross_profit,
                gas_cost_usd=gas_cost_usd,
                slippage_cost_usd=slippage_cost,
                net_profit_usd=gross_profit - gas_cost_usd - slippage_cost,
                optimal_amount_in=buy_quote.amount_in,
                risk_level=RiskLevel.MEDIUM,
            )

            opportunities.append(opp)
            logger.info(
                "opportunity_detected",
                opp_id=opp.id,
                buy_dex=buy_quote.dex.value,
                sell_dex=sell_quote.dex.value,
                chain=buy_quote.chain.value,
                net_profit=round(opp.net_profit_usd, 4),
            )

        return opportunities
