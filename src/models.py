"""Pydantic data contracts for MiMo Arbitrage Sniper."""

from __future__ import annotations

from datetime import datetime
from enum import Enum
from typing import Optional

from pydantic import BaseModel, Field


# ── Enums ──────────────────────────────────────────────────────────────────


class Chain(str, Enum):
    ETHEREUM = "ethereum"
    ARBITRUM = "arbitrum"
    OPTIMISM = "optimism"
    BASE = "base"


class DEX(str, Enum):
    UNISWAP_V3 = "uniswap_v3"
    SUSHISWAP = "sushiswap"
    CAMELOT = "camelot"
    AERODROME = "aerodrome"
    VELODROME = "velodrome"
    PANCAKESWAP = "pancakeswap"


class TradeStatus(str, Enum):
    PENDING = "pending"
    SCANNED = "scanned"
    CALCULATED = "calculated"
    MIMO_APPROVED = "mimo_approved"
    MIMO_REJECTED = "mimo_rejected"
    EXECUTING = "executing"
    EXECUTED = "executed"
    FAILED = "failed"
    ROLLED_BACK = "rolled_back"


class RiskLevel(str, Enum):
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"
    CRITICAL = "critical"


# ── Price & Market Data ────────────────────────────────────────────────────


class Token(BaseModel):
    """ERC-20 token metadata."""

    address: str = Field(..., description="Contract address")
    symbol: str = Field(..., description="Ticker symbol")
    decimals: int = Field(default=18, description="Token decimals")
    chain: Chain = Field(..., description="Chain where this token lives")


class PriceQuote(BaseModel):
    """A single price quote from a DEX."""

    dex: DEX = Field(..., description="Source DEX")
    chain: Chain = Field(..., description="Chain")
    token_in: Token = Field(..., description="Input token")
    token_out: Token = Field(..., description="Output token")
    amount_in: int = Field(..., description="Raw input amount (wei)")
    amount_out: int = Field(..., description="Raw output amount (wei)")
    price_impact_pct: float = Field(..., ge=0, description="Price impact percentage")
    timestamp: datetime = Field(default_factory=datetime.utcnow)
    gas_estimate_wei: int = Field(default=0, description="Estimated gas in wei")

    @property
    def effective_price(self) -> float:
        """Effective exchange rate (amount_out / amount_in), adjusted for decimals."""
        if self.amount_in == 0:
            return 0.0
        decimal_factor = 10 ** (self.token_in.decimals - self.token_out.decimals)
        return (self.amount_out / self.amount_in) * decimal_factor


class TokenPair(BaseModel):
    """A token pair to monitor for arbitrage."""

    token_a: Token
    token_b: Token
    chains: list[Chain] = Field(default_factory=list, description="Chains to scan")


# ── Arbitrage Opportunity ───────────────────────────────────────────────────


class ArbitrageOpportunity(BaseModel):
    """Detected arbitrage opportunity between two DEXes or chains."""

    id: str = Field(..., description="Unique opportunity ID")
    token_pair: TokenPair = Field(...)
    buy_quote: PriceQuote = Field(..., description="Where to buy")
    sell_quote: PriceQuote = Field(..., description="Where to sell")
    gross_profit_usd: float = Field(..., description="Gross profit before gas")
    net_profit_usd: float = Field(..., description="Net profit after gas & fees")
    gas_cost_usd: float = Field(..., description="Estimated gas cost in USD")
    slippage_cost_usd: float = Field(..., description="Estimated slippage cost")
    optimal_amount_in: int = Field(..., description="Optimal input amount (wei)")
    confidence: float = Field(default=0.0, ge=0, le=1, description="MiMo confidence score")
    risk_level: RiskLevel = Field(default=RiskLevel.MEDIUM)
    reasoning_chain: list[str] = Field(default_factory=list, description="MiMo reasoning steps")
    status: TradeStatus = Field(default=TradeStatus.SCANNED)
    detected_at: datetime = Field(default_factory=datetime.utcnow)

    @property
    def profit_margin_pct(self) -> float:
        if self.optimal_amount_in == 0:
            return 0.0
        return (self.net_profit_usd / self.gross_profit_usd * 100) if self.gross_profit_usd else 0.0


# ── MiMo Reasoning ─────────────────────────────────────────────────────────


class MiMoAnalysisRequest(BaseModel):
    """Request sent to MiMo V2.5 for arbitrage analysis."""

    opportunity: ArbitrageOpportunity = Field(...)
    chain_state: dict = Field(default_factory=dict, description="Current chain state (gas, congestion)")
    historical_spreads: list[float] = Field(default_factory=list, description="Recent spread history")
    mev_risk_score: float = Field(default=0.5, ge=0, le=1)
    liquidity_depth: float = Field(default=0.0, description="Available liquidity in USD")


class MiMoAnalysisResponse(BaseModel):
    """Structured response from MiMo V2.5 reasoning."""

    should_execute: bool = Field(..., description="Final decision")
    adjusted_amount_in: Optional[int] = Field(default=None, description="Adjusted input if different")
    confidence: float = Field(..., ge=0, le=1)
    risk_level: RiskLevel = Field(...)
    reasoning_steps: list[str] = Field(default_factory=list, description="Step-by-step reasoning")
    timing_recommendation: str = Field(default="immediate", description="When to execute")
    warnings: list[str] = Field(default_factory=list)
    model_version: str = Field(default="mimo-v2.5")
    tokens_used: int = Field(default=0, description="Total tokens consumed")


# ── Execution ──────────────────────────────────────────────────────────────


class TradeExecution(BaseModel):
    """Record of a trade execution."""

    id: str = Field(...)
    opportunity_id: str = Field(...)
    tx_hash: Optional[str] = Field(default=None)
    chain: Chain
    status: TradeStatus = Field(default=TradeStatus.PENDING)
    amount_in: int = Field(...)
    amount_out: int = Field(default=0)
    gas_used: int = Field(default=0)
    gas_price_gwei: float = Field(default=0.0)
    actual_profit_usd: float = Field(default=0.0)
    error: Optional[str] = Field(default=None)
    executed_at: Optional[datetime] = Field(default=None)
    mimo_reasoning: list[str] = Field(default_factory=list)


# ── Reporting ──────────────────────────────────────────────────────────────


class PerformanceReport(BaseModel):
    """Aggregated performance report."""

    period_start: datetime
    period_end: datetime
    total_scans: int = 0
    opportunities_detected: int = 0
    trades_executed: int = 0
    trades_profitable: int = 0
    total_profit_usd: float = 0.0
    total_gas_spent_usd: float = 0.0
    net_pnl_usd: float = 0.0
    avg_confidence: float = 0.0
    mimo_tokens_used: int = 0
    avg_reasoning_steps: float = 0.0
    win_rate_pct: float = 0.0
    chains_active: list[Chain] = Field(default_factory=list)
    dexes_used: list[DEX] = Field(default_factory=list)

    def compute_derived(self) -> None:
        """Compute derived metrics from raw counts."""
        self.net_pnl_usd = self.total_profit_usd - self.total_gas_spent_usd
        if self.trades_executed > 0:
            self.win_rate_pct = (self.trades_profitable / self.trades_executed) * 100


class ScanResult(BaseModel):
    """Result of a single scan cycle."""

    scan_id: str
    chain: Chain
    pairs_scanned: int = 0
    quotes_fetched: int = 0
    opportunities: list[ArbitrageOpportunity] = Field(default_factory=list)
    errors: list[str] = Field(default_factory=list)
    duration_ms: float = 0.0
    timestamp: datetime = Field(default_factory=datetime.utcnow)
