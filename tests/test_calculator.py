"""Tests for Calculator Agent."""

import pytest
import pytest_asyncio

from src.agents.calculator import CalculatorAgent
from src.models import (
    ArbitrageOpportunity,
    Chain,
    DEX,
    MiMoAnalysisResponse,
    PriceQuote,
    RiskLevel,
    Token,
    TokenPair,
    TradeStatus,
)


def _make_opportunity(
    buy_dex: DEX = DEX.UNISWAP_V3,
    sell_dex: DEX = DEX.SUSHISWAP,
    buy_amount_out: int = 1800 * 10**6,
    sell_amount_out: int = 1810 * 10**6,
    buy_gas: int = 150000,
    sell_gas: int = 180000,
) -> ArbitrageOpportunity:
    token_a = Token(address="0xaaa", symbol="WETH", decimals=18, chain=Chain.ETHEREUM)
    token_b = Token(address="0xbbb", symbol="USDC", decimals=6, chain=Chain.ETHEREUM)

    buy_quote = PriceQuote(
        dex=buy_dex, chain=Chain.ETHEREUM,
        token_in=token_a, token_out=token_b,
        amount_in=10**18, amount_out=buy_amount_out,
        price_impact_pct=0.05, gas_estimate_wei=buy_gas,
    )
    sell_quote = PriceQuote(
        dex=sell_dex, chain=Chain.ETHEREUM,
        token_in=token_a, token_out=token_b,
        amount_in=10**18, amount_out=sell_amount_out,
        price_impact_pct=0.08, gas_estimate_wei=sell_gas,
    )

    return ArbitrageOpportunity(
        id="calc-test-001",
        token_pair=TokenPair(token_a=token_a, token_b=token_b),
        buy_quote=buy_quote,
        sell_quote=sell_quote,
        gross_profit_usd=10.0,
        net_profit_usd=7.5,
        gas_cost_usd=2.0,
        slippage_cost_usd=0.5,
        optimal_amount_in=10**18,
        confidence=0.0,
        risk_level=RiskLevel.MEDIUM,
    )


class TestCalculatorAgent:
    @pytest.fixture
    def calculator(self) -> CalculatorAgent:
        return CalculatorAgent(
            eth_price_usd=1800.0,
            min_profit_usd=2.0,
            max_gas_gwei=100.0,
        )

    def test_gas_cost_estimate(self, calculator: CalculatorAgent):
        # 200000 gas units at 30 gwei = 0.006 ETH = $10.80
        cost = calculator.estimate_gas_cost_usd(200000, 30.0)
        assert abs(cost - 10.80) < 0.01

    def test_gas_cost_zero(self, calculator: CalculatorAgent):
        cost = calculator.estimate_gas_cost_usd(0, 30.0)
        assert cost == 0.0

    @pytest.mark.asyncio
    async def test_get_gas_price(self, calculator: CalculatorAgent):
        gas = await calculator.get_gas_price(Chain.ETHEREUM)
        assert gas > 0
        assert isinstance(gas, float)

    @pytest.mark.asyncio
    async def test_calculate_profitability(self, calculator: CalculatorAgent):
        opp = _make_opportunity()
        result = await calculator.calculate_profitability(opp)

        assert result.status == TradeStatus.CALCULATED
        assert result.gas_cost_usd > 0
        assert result.slippage_cost_usd >= 0
        assert result.net_profit_usd < result.gross_profit_usd

    @pytest.mark.asyncio
    async def test_mimo_analyze_approve(self, calculator: CalculatorAgent):
        opp = _make_opportunity(buy_amount_out=1800 * 10**6, sell_amount_out=1815 * 10**6)
        opp.net_profit_usd = 15.0  # Well above min threshold

        response = await calculator.mimo_analyze(opp)

        assert isinstance(response, MiMoAnalysisResponse)
        assert response.should_execute is True
        assert response.confidence > 0
        assert len(response.reasoning_steps) >= 5
        assert response.model_version == "mimo-v2.5"

    @pytest.mark.asyncio
    async def test_mimo_analyze_reject_low_profit(self, calculator: CalculatorAgent):
        opp = _make_opportunity(buy_amount_out=1800 * 10**6, sell_amount_out=1800 * 10**6)
        opp.net_profit_usd = 0.5  # Below min threshold

        response = await calculator.mimo_analyze(opp)

        assert response.should_execute is False
        assert response.risk_level in (RiskLevel.HIGH, RiskLevel.CRITICAL)

    @pytest.mark.asyncio
    async def test_evaluate_pipeline(self, calculator: CalculatorAgent):
        opp = _make_opportunity(buy_amount_out=1800 * 10**6, sell_amount_out=1812 * 10**6)

        updated_opp, analysis = await calculator.evaluate(opp)

        assert updated_opp.status in (TradeStatus.MIMO_APPROVED, TradeStatus.MIMO_REJECTED)
        assert updated_opp.confidence > 0
        assert len(updated_opp.reasoning_chain) > 0
        assert analysis.tokens_used > 0

    @pytest.mark.asyncio
    async def test_close(self, calculator: CalculatorAgent):
        await calculator.close()
