"""Tests for Pydantic data models."""

import pytest
from datetime import datetime

from src.models import (
    ArbitrageOpportunity,
    Chain,
    DEX,
    MiMoAnalysisRequest,
    MiMoAnalysisResponse,
    PerformanceReport,
    PriceQuote,
    RiskLevel,
    ScanResult,
    Token,
    TokenPair,
    TradeExecution,
    TradeStatus,
)


class TestToken:
    def test_token_creation(self):
        token = Token(
            address="0xC02aaA39b223FE8D0A0e5C4F27eAD9083C756Cc2",
            symbol="WETH",
            decimals=18,
            chain=Chain.ETHEREUM,
        )
        assert token.symbol == "WETH"
        assert token.decimals == 18
        assert token.chain == Chain.ETHEREUM

    def test_token_default_decimals(self):
        token = Token(
            address="0x1234567890123456789012345678901234567890",
            symbol="USDC",
            chain=Chain.ARBITRUM,
        )
        assert token.decimals == 18


class TestPriceQuote:
    def _make_quote(self, amount_in: int = 10**18, amount_out: int = 1800 * 10**6) -> PriceQuote:
        return PriceQuote(
            dex=DEX.UNISWAP_V3,
            chain=Chain.ETHEREUM,
            token_in=Token(address="0xaaa", symbol="WETH", decimals=18, chain=Chain.ETHEREUM),
            token_out=Token(address="0xbbb", symbol="USDC", decimals=6, chain=Chain.ETHEREUM),
            amount_in=amount_in,
            amount_out=amount_out,
            price_impact_pct=0.05,
        )

    def test_effective_price(self):
        quote = self._make_quote(amount_in=10**18, amount_out=1800 * 10**6)
        # effective_price = (amount_out / amount_in) * 10**(18-6) = (1800e6 / 1e18) * 1e12 = 1800
        assert quote.effective_price == 1800.0

    def test_effective_price_zero_division(self):
        quote = self._make_quote(amount_in=0)
        assert quote.effective_price == 0.0


class TestArbitrageOpportunity:
    def _make_opportunity(self) -> ArbitrageOpportunity:
        token_a = Token(address="0xaaa", symbol="WETH", decimals=18, chain=Chain.ETHEREUM)
        token_b = Token(address="0xbbb", symbol="USDC", decimals=6, chain=Chain.ETHEREUM)

        buy_quote = PriceQuote(
            dex=DEX.UNISWAP_V3, chain=Chain.ETHEREUM,
            token_in=token_a, token_out=token_b,
            amount_in=10**18, amount_out=1800 * 10**6,
            price_impact_pct=0.05, gas_estimate_wei=150000,
        )
        sell_quote = PriceQuote(
            dex=DEX.SUSHISWAP, chain=Chain.ETHEREUM,
            token_in=token_a, token_out=token_b,
            amount_in=10**18, amount_out=1810 * 10**6,
            price_impact_pct=0.08, gas_estimate_wei=180000,
        )

        return ArbitrageOpportunity(
            id="test-001",
            token_pair=TokenPair(token_a=token_a, token_b=token_b),
            buy_quote=buy_quote,
            sell_quote=sell_quote,
            gross_profit_usd=10.0,
            net_profit_usd=7.5,
            gas_cost_usd=2.0,
            slippage_cost_usd=0.5,
            optimal_amount_in=10**18,
            confidence=0.85,
            risk_level=RiskLevel.MEDIUM,
        )

    def test_opportunity_creation(self):
        opp = self._make_opportunity()
        assert opp.id == "test-001"
        assert opp.net_profit_usd == 7.5
        assert opp.confidence == 0.85

    def test_profit_margin(self):
        opp = self._make_opportunity()
        assert opp.profit_margin_pct == 75.0  # 7.5 / 10.0 * 100

    def test_profit_margin_zero_gross(self):
        opp = self._make_opportunity()
        opp.gross_profit_usd = 0.0
        assert opp.profit_margin_pct == 0.0


class TestMiMoAnalysis:
    def test_request_creation(self):
        opp = ArbitrageOpportunity(
            id="test", token_pair=TokenPair(
                token_a=Token(address="0x1", symbol="A", chain=Chain.ETHEREUM),
                token_b=Token(address="0x2", symbol="B", chain=Chain.ETHEREUM),
            ),
            buy_quote=PriceQuote(
                dex=DEX.UNISWAP_V3, chain=Chain.ETHEREUM,
                token_in=Token(address="0x1", symbol="A", chain=Chain.ETHEREUM),
                token_out=Token(address="0x2", symbol="B", chain=Chain.ETHEREUM),
                amount_in=1000, amount_out=2000, price_impact_pct=0.1,
            ),
            sell_quote=PriceQuote(
                dex=DEX.SUSHISWAP, chain=Chain.ETHEREUM,
                token_in=Token(address="0x1", symbol="A", chain=Chain.ETHEREUM),
                token_out=Token(address="0x2", symbol="B", chain=Chain.ETHEREUM),
                amount_in=1000, amount_out=2100, price_impact_pct=0.1,
            ),
            gross_profit_usd=100.0,
            net_profit_usd=90.0,
            gas_cost_usd=8.0,
            slippage_cost_usd=2.0,
            optimal_amount_in=1000,
        )
        request = MiMoAnalysisRequest(opportunity=opp)
        assert request.mev_risk_score == 0.5

    def test_response_creation(self):
        response = MiMoAnalysisResponse(
            should_execute=True,
            confidence=0.9,
            risk_level=RiskLevel.LOW,
            reasoning_steps=["Step 1", "Step 2"],
            tokens_used=2500,
        )
        assert response.should_execute is True
        assert response.model_version == "mimo-v2.5"


class TestPerformanceReport:
    def test_compute_derived(self):
        report = PerformanceReport(
            period_start=datetime(2026, 1, 1),
            period_end=datetime(2026, 1, 2),
            trades_executed=10,
            trades_profitable=7,
            total_profit_usd=150.0,
            total_gas_spent_usd=30.0,
        )
        report.compute_derived()
        assert report.net_pnl_usd == 120.0
        assert report.win_rate_pct == 70.0

    def test_compute_derived_zero_trades(self):
        report = PerformanceReport(
            period_start=datetime(2026, 1, 1),
            period_end=datetime(2026, 1, 2),
        )
        report.compute_derived()
        assert report.win_rate_pct == 0.0
        assert report.net_pnl_usd == 0.0


class TestEnums:
    def test_chain_values(self):
        assert Chain.ETHEREUM.value == "ethereum"
        assert Chain.ARBITRUM.value == "arbitrum"
        assert Chain.OPTIMISM.value == "optimism"
        assert Chain.BASE.value == "base"

    def test_dex_values(self):
        assert DEX.UNISWAP_V3.value == "uniswap_v3"
        assert DEX.SUSHISWAP.value == "sushiswap"
        assert DEX.CAMELOT.value == "camelot"

    def test_trade_status_values(self):
        assert TradeStatus.PENDING.value == "pending"
        assert TradeStatus.MIMO_APPROVED.value == "mimo_approved"
        assert TradeStatus.MIMO_REJECTED.value == "mimo_rejected"
        assert TradeStatus.EXECUTED.value == "executed"
        assert TradeStatus.ROLLED_BACK.value == "rolled_back"

    def test_risk_level_values(self):
        assert RiskLevel.LOW.value == "low"
        assert RiskLevel.CRITICAL.value == "critical"
