"""MiMo Arbitrage Sniper — Main orchestrator.

Coordinates the full arbitrage pipeline:
    Scan → Calculate → MiMo Reason → Execute → Report
"""

from __future__ import annotations

import asyncio
import os
import signal
import sys
from datetime import datetime
from typing import Optional

import structlog
from dotenv import load_dotenv

from src.agents.calculator import CalculatorAgent
from src.agents.executor import ExecutorAgent
from src.agents.reporter import ReporterAgent
from src.agents.scanner import ScannerAgent
from src.models import Chain, TradeStatus

# ── Setup ──────────────────────────────────────────────────────────────────

load_dotenv()

structlog.configure(
    processors=[
        structlog.processors.TimeStamper(fmt="iso"),
        structlog.processors.add_log_level,
        structlog.dev.ConsoleRenderer(),
    ],
    wrapper_class=structlog.BoundLogger,
    context_class=dict,
    logger_factory=structlog.PrintLoggerFactory(),
)

logger = structlog.get_logger(__name__)


# ── Configuration ──────────────────────────────────────────────────────────


class SniperConfig:
    """Configuration loaded from environment."""

    def __init__(self) -> None:
        self.dry_run: bool = os.getenv("DRY_RUN", "true").lower() == "true"
        self.paper_trading: bool = os.getenv("PAPER_TRADING", "false").lower() == "true"
        self.min_profit_usd: float = float(os.getenv("MIN_PROFIT_USD", "2.0"))
        self.max_gas_gwei: float = float(os.getenv("MAX_GAS_GWEI", "100"))
        self.scan_interval: int = int(os.getenv("SCAN_INTERVAL_SEC", "5"))
        self.mimo_api_key: str = os.getenv("MIMO_API_KEY", "")
        self.private_key: str = os.getenv("PRIVATE_KEY", "")
        self.log_level: str = os.getenv("LOG_LEVEL", "INFO")
        self.report_dir: str = os.getenv("REPORT_DIR", "reports")

        self.rpc_urls: dict[Chain, str] = {}
        for chain_name, env_var in [
            (Chain.ETHEREUM, "ETH_RPC_URL"),
            (Chain.ARBITRUM, "ARBITRUM_RPC_URL"),
            (Chain.OPTIMISM, "OPTIMISM_RPC_URL"),
            (Chain.BASE, "BASE_RPC_URL"),
        ]:
            url = os.getenv(env_var, "")
            if url:
                self.rpc_urls[chain_name] = url

    @property
    def is_live(self) -> bool:
        return not self.dry_run and not self.paper_trading

    def describe(self) -> str:
        mode = "LIVE" if self.is_live else ("PAPER" if self.paper_trading else "DRY_RUN")
        return (
            f"Mode: {mode} | "
            f"Min Profit: ${self.min_profit_usd} | "
            f"Max Gas: {self.max_gas_gwei} gwei | "
            f"Scan Interval: {self.scan_interval}s | "
            f"Chains: {', '.join(c.value for c in self.rpc_urls)} | "
            f"MiMo: {'configured' if self.mimo_api_key else 'simulated'}"
        )


# ── Orchestrator ───────────────────────────────────────────────────────────


class SniperOrchestrator:
    """Main orchestrator that coordinates all agents.

    Pipeline per cycle:
        1. ScannerAgent.scan_all()          — fetch prices from all DEXes
        2. CalculatorAgent.evaluate()       — compute profitability + MiMo reasoning
        3. ExecutorAgent.execute()          — atomic trade execution
        4. ReporterAgent.record_*()         — track P&L and metrics
    """

    def __init__(self, config: SniperConfig) -> None:
        self.config = config
        self.scanner = ScannerAgent(rpc_urls=config.rpc_urls)
        self.calculator = CalculatorAgent(
            min_profit_usd=config.min_profit_usd,
            max_gas_gwei=config.max_gas_gwei,
            mimo_api_key=config.mimo_api_key,
        )
        self.executor = ExecutorAgent(
            dry_run=config.dry_run,
            paper_trading=config.paper_trading,
            private_key=config.private_key,
            rpc_urls=config.rpc_urls,
        )
        self.reporter = ReporterAgent(report_dir=config.report_dir)

        self._running = False
        self._cycle_count = 0

    async def start(self) -> None:
        """Start the arbitrage sniper loop."""
        self._running = True
        logger.info("sniper_starting", config=self.config.describe())

        # Handle graceful shutdown
        loop = asyncio.get_running_loop()
        for sig in (signal.SIGINT, signal.SIGTERM):
            loop.add_signal_handler(sig, self._shutdown)

        try:
            while self._running:
                await self._scan_cycle()
                self._cycle_count += 1

                if self._cycle_count % 10 == 0:
                    self.reporter.print_summary()

                await asyncio.sleep(self.config.scan_interval)
        except asyncio.CancelledError:
            logger.info("sniper_cancelled")
        finally:
            await self._cleanup()

    async def _scan_cycle(self) -> None:
        """Execute a single scan cycle through the full pipeline."""
        cycle_start = datetime.utcnow()
        logger.info("cycle_started", cycle=self._cycle_count)

        # ── Step 1: Scan ────────────────────────────────────────────────
        scan_result = await self.scanner.scan_all()
        self.reporter.record_scan(scan_result.scan_id, len(scan_result.opportunities))

        if scan_result.errors:
            for err in scan_result.errors:
                logger.warning("scan_error", error=err)

        if not scan_result.opportunities:
            logger.debug("cycle_no_opportunities", cycle=self._cycle_count)
            return

        # ── Step 2: Calculate + MiMo Reasoning ──────────────────────────
        approved = []
        for opp in scan_result.opportunities:
            self.reporter.record_opportunity(opp)

            updated_opp, analysis = await self.calculator.evaluate(opp)
            self.reporter.record_mimo_usage(analysis.tokens_used, len(analysis.reasoning_steps))

            if updated_opp.status == TradeStatus.MIMO_APPROVED:
                approved.append(updated_opp)
                logger.info(
                    "mimo_approved",
                    opp_id=updated_opp.id,
                    confidence=round(updated_opp.confidence, 3),
                    net_profit=round(updated_opp.net_profit_usd, 4),
                )
            else:
                logger.debug(
                    "mimo_rejected",
                    opp_id=updated_opp.id,
                    confidence=round(updated_opp.confidence, 3),
                    reason=updated_opp.reasoning_chain[-1] if updated_opp.reasoning_chain else "unknown",
                )

        if not approved:
            logger.debug("cycle_no_approved", cycle=self._cycle_count)
            return

        # ── Step 3: Execute ─────────────────────────────────────────────
        for opp in approved:
            execution = await self.executor.execute(opp)
            self.reporter.record_execution(execution)

            if execution.status == TradeStatus.EXECUTED:
                logger.info(
                    "trade_executed",
                    exec_id=execution.id,
                    profit=round(execution.actual_profit_usd, 4),
                )
            elif execution.status == TradeStatus.FAILED:
                logger.error(
                    "trade_failed",
                    exec_id=execution.id,
                    error=execution.error,
                )

        # ── Step 4: Periodic reports ────────────────────────────────────
        duration_ms = (datetime.utcnow() - cycle_start).total_seconds() * 1000
        logger.info(
            "cycle_complete",
            cycle=self._cycle_count,
            duration_ms=round(duration_ms, 1),
            opportunities=len(scan_result.opportunities),
            approved=len(approved),
            executed=sum(
                1 for e in [self.executor.executions[-1]] if e.status == TradeStatus.EXECUTED
            ) if self.executor.executions else 0,
        )

    def _shutdown(self) -> None:
        """Handle graceful shutdown signal."""
        logger.info("shutdown_signal_received")
        self._running = False

    async def _cleanup(self) -> None:
        """Clean up resources and print final report."""
        logger.info("cleanup_started")
        self.reporter.print_summary()

        # Export reports
        csv_path = self.reporter.export_csv()
        json_path = self.reporter.export_json()
        reasoning_path = self.reporter.export_mimo_reasoning_log()

        logger.info(
            "reports_exported",
            csv=str(csv_path),
            json=str(json_path),
            reasoning=str(reasoning_path),
        )

        await self.scanner.close()
        await self.calculator.close()
        logger.info("sniper_stopped")


# ── Single-Shot Mode ───────────────────────────────────────────────────────


async def run_single_shot(config: SniperConfig) -> None:
    """Run a single scan cycle and exit. Useful for testing and cron jobs."""
    orchestrator = SniperOrchestrator(config)

    try:
        await orchestrator._scan_cycle()
        orchestrator.reporter.print_summary()
        orchestrator.reporter.export_json()
        orchestrator.reporter.export_mimo_reasoning_log()
    finally:
        await orchestrator._cleanup()


# ── CLI Entry Point ────────────────────────────────────────────────────────


def main() -> None:
    """CLI entry point."""
    import argparse

    parser = argparse.ArgumentParser(
        description="MiMo Arbitrage Sniper — Multi-Chain Arbitrage System",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Examples:
  python -m src.sniper --dry-run              # Simulation mode (default)
  python -m src.sniper --paper-trading        # Paper trading
  python -m src.sniper --live                 # LIVE TRADING (real money!)
  python -m src.sniper --single-shot          # Run once and exit
        """,
    )
    parser.add_argument("--dry-run", action="store_true", default=True, help="Dry run mode (default)")
    parser.add_argument("--paper-trading", action="store_true", help="Paper trading mode")
    parser.add_argument("--live", action="store_true", help="LIVE trading mode (real money)")
    parser.add_argument("--single-shot", action="store_true", help="Run once and exit")
    parser.add_argument("--min-profit-usd", type=float, default=None, help="Minimum profit threshold in USD")
    parser.add_argument("--max-gas-gwei", type=float, default=None, help="Maximum gas price in gwei")
    parser.add_argument("--scan-interval", type=int, default=None, help="Scan interval in seconds")

    args = parser.parse_args()

    config = SniperConfig()

    if args.paper_trading:
        config.dry_run = False
        config.paper_trading = True
    elif args.live:
        config.dry_run = False
        config.paper_trading = False

    if args.min_profit_usd is not None:
        config.min_profit_usd = args.min_profit_usd
    if args.max_gas_gwei is not None:
        config.max_gas_gwei = args.max_gas_gwei
    if args.scan_interval is not None:
        config.scan_interval = args.scan_interval

    logger.info("config_loaded", config=config.describe())

    if config.is_live:
        print("\n⚠️  WARNING: Running in LIVE mode with REAL MONEY!")
        print("    Press Ctrl+C within 5 seconds to abort...")
        try:
            asyncio.sleep(5)
        except KeyboardInterrupt:
            print("\nAborted.")
            sys.exit(0)

    if args.single_shot:
        asyncio.run(run_single_shot(config))
    else:
        orchestrator = SniperOrchestrator(config)
        asyncio.run(orchestrator.start())


if __name__ == "__main__":
    main()
