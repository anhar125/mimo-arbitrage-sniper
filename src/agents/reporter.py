"""Reporter Agent — P&L tracking, performance reporting, and dashboard."""

from __future__ import annotations

import csv
import json
from datetime import datetime, timedelta
from pathlib import Path
from typing import Optional

import structlog

from src.models import (
    ArbitrageOpportunity,
    Chain,
    DEX,
    PerformanceReport,
    RiskLevel,
    TradeExecution,
    TradeStatus,
)

logger = structlog.get_logger(__name__)


class ReporterAgent:
    """Tracks performance metrics and generates reports.

    Features:
    - Real-time P&L tracking
    - Periodic performance summaries (hourly, daily)
    - CSV export for tax reporting
    - MiMo reasoning chain logging
    - Chain-by-chain and DEX-by-DEX breakdowns
    """

    def __init__(self, report_dir: str = "reports") -> None:
        self.report_dir = Path(report_dir)
        self.report_dir.mkdir(parents=True, exist_ok=True)

        self.opportunities: list[ArbitrageOpportunity] = []
        self.executions: list[TradeExecution] = []
        self.scan_count: int = 0
        self.mimo_tokens_used: int = 0
        self.total_reasoning_steps: int = 0
        self._start_time = datetime.utcnow()

    # ── Recording ───────────────────────────────────────────────────────

    def record_scan(self, scan_id: str, opportunities_found: int) -> None:
        """Record a scan cycle."""
        self.scan_count += 1
        logger.debug(
            "scan_recorded",
            scan_id=scan_id,
            total_scans=self.scan_count,
            opportunities=opportunities_found,
        )

    def record_opportunity(self, opportunity: ArbitrageOpportunity) -> None:
        """Record a detected opportunity."""
        self.opportunities.append(opportunity)
        logger.info(
            "opportunity_recorded",
            opp_id=opportunity.id,
            net_profit=round(opportunity.net_profit_usd, 4),
            status=opportunity.status.value,
        )

    def record_execution(self, execution: TradeExecution) -> None:
        """Record a trade execution."""
        self.executions.append(execution)
        logger.info(
            "execution_recorded",
            exec_id=execution.id,
            status=execution.status.value,
            profit=round(execution.actual_profit_usd, 4),
        )

    def record_mimo_usage(self, tokens: int, reasoning_steps: int) -> None:
        """Record MiMo V2.5 token consumption."""
        self.mimo_tokens_used += tokens
        self.total_reasoning_steps += reasoning_steps

    # ── Reporting ───────────────────────────────────────────────────────

    def generate_report(self) -> PerformanceReport:
        """Generate a comprehensive performance report."""
        now = datetime.utcnow()

        executed = [e for e in self.executions if e.status == TradeStatus.EXECUTED]
        profitable = [e for e in executed if e.actual_profit_usd > 0]
        total_profit = sum(e.actual_profit_usd for e in executed)
        total_gas = sum(
            e.gas_used * e.gas_price_gwei * 1e-9 * 1800  # Convert to USD
            for e in executed
        )

        approved_opps = [o for o in self.opportunities if o.status == TradeStatus.MIMO_APPROVED]
        avg_confidence = (
            sum(o.confidence for o in approved_opps) / len(approved_opps)
            if approved_opps
            else 0.0
        )
        avg_reasoning = (
            self.total_reasoning_steps / len(approved_opps)
            if approved_opps
            else 0.0
        )

        chains_active = list({e.chain for e in self.executions})
        dexes_used = list({e.chain for e in self.executions})  # In real impl, track DEX

        report = PerformanceReport(
            period_start=self._start_time,
            period_end=now,
            total_scans=self.scan_count,
            opportunities_detected=len(self.opportunities),
            trades_executed=len(executed),
            trades_profitable=len(profitable),
            total_profit_usd=round(total_profit, 4),
            total_gas_spent_usd=round(total_gas, 4),
            net_pnl_usd=round(total_profit - total_gas, 4),
            avg_confidence=round(avg_confidence, 3),
            mimo_tokens_used=self.mimo_tokens_used,
            avg_reasoning_steps=round(avg_reasoning, 1),
            win_rate_pct=round(len(profitable) / len(executed) * 100, 1) if executed else 0.0,
            chains_active=chains_active,
        )
        report.compute_derived()

        return report

    def print_summary(self) -> str:
        """Print a formatted summary to stdout and return it."""
        report = self.generate_report()
        duration = report.period_end - report.period_start

        lines = [
            "",
            "=" * 60,
            "  📊 MiMo Arbitrage Sniper — Performance Summary",
            "=" * 60,
            f"  Period:        {duration}",
            f"  Scans:         {report.total_scans:,}",
            f"  Opportunities: {report.opportunities_detected}",
            f"  Trades:        {report.trades_executed} executed / {report.trades_profitable} profitable",
            f"  Win Rate:      {report.win_rate_pct}%",
            "-" * 60,
            f"  Total Profit:  ${report.total_profit_usd:,.4f}",
            f"  Gas Spent:     ${report.total_gas_spent_usd:,.4f}",
            f"  Net P&L:       ${report.net_pnl_usd:,.4f}",
            "-" * 60,
            f"  MiMo Tokens:   {report.mimo_tokens_used:,}",
            f"  Avg Reasoning: {report.avg_reasoning_steps} steps/opportunity",
            f"  Avg Confidence: {report.avg_confidence:.1%}",
            "=" * 60,
            "",
        ]

        summary = "\n".join(lines)
        print(summary)
        return summary

    # ── Export ──────────────────────────────────────────────────────────

    def export_csv(self, filename: str | None = None) -> Path:
        """Export execution history to CSV for tax reporting."""
        ts = datetime.utcnow().strftime("%Y%m%d_%H%M%S")
        path = self.report_dir / (filename or f"trades_{ts}.csv")

        with open(path, "w", newline="") as f:
            writer = csv.writer(f)
            writer.writerow([
                "exec_id", "opp_id", "chain", "status", "amount_in",
                "amount_out", "gas_used", "gas_price_gwei", "profit_usd",
                "error", "executed_at",
            ])
            for e in self.executions:
                writer.writerow([
                    e.id,
                    e.opportunity_id,
                    e.chain.value,
                    e.status.value,
                    e.amount_in,
                    e.amount_out,
                    e.gas_used,
                    e.gas_price_gwei,
                    e.actual_profit_usd,
                    e.error or "",
                    e.executed_at.isoformat() if e.executed_at else "",
                ])

        logger.info("csv_exported", path=str(path), rows=len(self.executions))
        return path

    def export_json(self, filename: str | None = None) -> Path:
        """Export full report as JSON."""
        ts = datetime.utcnow().strftime("%Y%m%d_%H%M%S")
        path = self.report_dir / (filename or f"report_{ts}.json")

        report = self.generate_report()
        data = {
            "report": report.model_dump(mode="json"),
            "executions": [e.model_dump(mode="json") for e in self.executions],
            "opportunities_summary": {
                "total": len(self.opportunities),
                "approved": sum(1 for o in self.opportunities if o.status == TradeStatus.MIMO_APPROVED),
                "rejected": sum(1 for o in self.opportunities if o.status == TradeStatus.MIMO_REJECTED),
            },
        }

        with open(path, "w") as f:
            json.dump(data, f, indent=2, default=str)

        logger.info("json_exported", path=str(path))
        return path

    def export_mimo_reasoning_log(self, filename: str | None = None) -> Path:
        """Export MiMo reasoning chains for analysis."""
        ts = datetime.utcnow().strftime("%Y%m%d_%H%M%S")
        path = self.report_dir / (filename or f"mimo_reasoning_{ts}.json")

        reasoning_data = []
        for opp in self.opportunities:
            if opp.reasoning_chain:
                reasoning_data.append({
                    "opportunity_id": opp.id,
                    "status": opp.status.value,
                    "confidence": opp.confidence,
                    "risk_level": opp.risk_level.value,
                    "net_profit_usd": opp.net_profit_usd,
                    "reasoning_steps": opp.reasoning_chain,
                    "timestamp": opp.detected_at.isoformat(),
                })

        with open(path, "w") as f:
            json.dump(reasoning_data, f, indent=2)

        logger.info("reasoning_log_exported", path=str(path), entries=len(reasoning_data))
        return path
