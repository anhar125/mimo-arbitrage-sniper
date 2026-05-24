"""Tests for the Sniper Orchestrator."""

import pytest
import pytest_asyncio

from src.sniper import SniperConfig, SniperOrchestrator


class TestSniperConfig:
    def test_default_config(self, monkeypatch):
        # Clear env vars to get defaults
        monkeypatch.delenv("DRY_RUN", raising=False)
        monkeypatch.delenv("PAPER_TRADING", raising=False)
        monkeypatch.delenv("MIN_PROFIT_USD", raising=False)
        monkeypatch.delenv("MAX_GAS_GWEI", raising=False)
        monkeypatch.delenv("SCAN_INTERVAL_SEC", raising=False)
        monkeypatch.delenv("MIMO_API_KEY", raising=False)
        monkeypatch.delenv("PRIVATE_KEY", raising=False)

        config = SniperConfig()
        assert config.dry_run is True
        assert config.paper_trading is False
        assert config.min_profit_usd == 2.0
        assert config.max_gas_gwei == 100
        assert config.scan_interval == 5

    def test_is_live(self, monkeypatch):
        monkeypatch.setenv("DRY_RUN", "true")
        config = SniperConfig()
        assert config.is_live is False

        monkeypatch.setenv("DRY_RUN", "false")
        monkeypatch.setenv("PAPER_TRADING", "false")
        config = SniperConfig()
        assert config.is_live is True

    def test_describe(self, monkeypatch):
        monkeypatch.setenv("DRY_RUN", "true")
        config = SniperConfig()
        desc = config.describe()
        assert "DRY_RUN" in desc
        assert "Min Profit" in desc


class TestSniperOrchestrator:
    @pytest.fixture
    def orchestrator(self, monkeypatch) -> SniperOrchestrator:
        monkeypatch.setenv("DRY_RUN", "true")
        monkeypatch.setenv("PAPER_TRADING", "false")
        config = SniperConfig()
        return SniperOrchestrator(config)

    def test_orchestrator_creation(self, orchestrator: SniperOrchestrator):
        assert orchestrator.config is not None
        assert orchestrator.scanner is not None
        assert orchestrator.calculator is not None
        assert orchestrator.executor is not None
        assert orchestrator.reporter is not None

    def test_initial_state(self, orchestrator: SniperOrchestrator):
        assert orchestrator._running is False
        assert orchestrator._cycle_count == 0
        assert len(orchestrator.executor.executions) == 0

    @pytest.mark.asyncio
    async def test_single_scan_cycle(self, orchestrator: SniperOrchestrator):
        """Test a single scan cycle without the loop."""
        await orchestrator._scan_cycle()
        # After one cycle, reporter should have recorded scans
        assert orchestrator.reporter.scan_count >= 1
        orchestrator._cycle_count = 1

    @pytest.mark.asyncio
    async def test_cleanup(self, orchestrator: SniperOrchestrator):
        """Test cleanup doesn't raise."""
        await orchestrator._cleanup()

    def test_shutdown_sets_running_false(self, orchestrator: SniperOrchestrator):
        orchestrator._running = True
        orchestrator._shutdown()
        assert orchestrator._running is False


class TestIntegration:
    """Integration tests for the full pipeline."""

    @pytest.mark.asyncio
    async def test_full_dry_run_pipeline(self, monkeypatch):
        """Run the full pipeline in dry-run mode once."""
        monkeypatch.setenv("DRY_RUN", "true")
        monkeypatch.setenv("PAPER_TRADING", "false")

        config = SniperConfig()
        orchestrator = SniperOrchestrator(config)

        # Run a few cycles
        for _ in range(3):
            await orchestrator._scan_cycle()

        assert orchestrator.reporter.scan_count == 3

        # Generate report
        report = orchestrator.reporter.generate_report()
        assert report.total_scans == 3

        # Cleanup
        await orchestrator._cleanup()
