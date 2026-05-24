"""Tests for Scanner Agent."""

import pytest
import pytest_asyncio
import asyncio

from src.agents.scanner import ScannerAgent, DEFAULT_PAIRS
from src.models import Chain, DEX, Token


class TestScannerAgent:
    """Tests for the multi-chain price scanner."""

    @pytest.fixture
    def scanner(self) -> ScannerAgent:
        return ScannerAgent(
            rpc_urls={
                Chain.ETHEREUM: "https://eth.example.com",
                Chain.ARBITRUM: "https://arb.example.com",
                Chain.OPTIMISM: "https://opt.example.com",
                Chain.BASE: "https://base.example.com",
            }
        )

    @pytest.mark.asyncio
    async def test_fetch_uniswap_v3_quote(self, scanner: ScannerAgent):
        quote = await scanner.fetch_uniswap_v3_quote(
            chain=Chain.ETHEREUM,
            token_in=DEFAULT_PAIRS[0].token_a,
            token_out=DEFAULT_PAIRS[0].token_b,
            amount_in=10**18,
        )
        assert quote is not None
        assert quote.dex == DEX.UNISWAP_V3
        assert quote.chain == Chain.ETHEREUM
        assert quote.amount_in == 10**18
        assert quote.amount_out > 0
        assert quote.price_impact_pct >= 0

    @pytest.mark.asyncio
    async def test_fetch_sushiswap_quote(self, scanner: ScannerAgent):
        quote = await scanner.fetch_sushiswap_quote(
            chain=Chain.ETHEREUM,
            token_in=DEFAULT_PAIRS[0].token_a,
            token_out=DEFAULT_PAIRS[0].token_b,
            amount_in=10**18,
        )
        assert quote is not None
        assert quote.dex == DEX.SUSHISWAP

    @pytest.mark.asyncio
    async def test_fetch_camelot_quote_ethereum_returns_none(self, scanner: ScannerAgent):
        """Camelot only exists on Arbitrum."""
        quote = await scanner.fetch_camelot_quote(
            chain=Chain.ETHEREUM,
            token_in=DEFAULT_PAIRS[0].token_a,
            token_out=DEFAULT_PAIRS[0].token_b,
            amount_in=10**18,
        )
        assert quote is None

    @pytest.mark.asyncio
    async def test_fetch_camelot_quote_arbitrum(self, scanner: ScannerAgent):
        arb_token = Token(
            address="0x82aF49447D8a07e3bd95BD0d56f35241523fBab1",
            symbol="WETH", decimals=18, chain=Chain.ARBITRUM,
        )
        usdc_token = Token(
            address="0xaf88d065e77c8cC2239327C5EDb3A432268e5831",
            symbol="USDC", decimals=6, chain=Chain.ARBITRUM,
        )
        quote = await scanner.fetch_camelot_quote(
            chain=Chain.ARBITRUM,
            token_in=arb_token,
            token_out=usdc_token,
            amount_in=10**18,
        )
        assert quote is not None
        assert quote.dex == DEX.CAMELOT
        assert quote.chain == Chain.ARBITRUM

    @pytest.mark.asyncio
    async def test_scan_pair(self, scanner: ScannerAgent):
        quotes = await scanner.scan_pair(DEFAULT_PAIRS[0], amount_in=10**18)
        assert len(quotes) > 0
        assert all(q.amount_out > 0 for q in quotes)

    @pytest.mark.asyncio
    async def test_scan_all(self, scanner: ScannerAgent):
        result = await scanner.scan_all(amount_in=10**18)
        assert result.scan_id is not None
        assert result.pairs_scanned == len(DEFAULT_PAIRS)
        assert result.quotes_fetched > 0

    @pytest.mark.asyncio
    async def test_opportunity_detection(self, scanner: ScannerAgent):
        result = await scanner.scan_all(amount_in=10**18)
        # Opportunities should be detected when there are spread differences
        # The simulated quotes have slightly different prices, so we should find some
        assert isinstance(result.opportunities, list)

    @pytest.mark.asyncio
    async def test_detect_opportunities_empty(self, scanner: ScannerAgent):
        opportunities = scanner._detect_opportunities([])
        assert len(opportunities) == 0

    @pytest.mark.asyncio
    async def test_close(self, scanner: ScannerAgent):
        # Ensure close doesn't raise
        await scanner.close()

    def test_default_pairs_loaded(self):
        assert len(DEFAULT_PAIRS) > 0
        assert all(p.token_a and p.token_b for p in DEFAULT_PAIRS)
