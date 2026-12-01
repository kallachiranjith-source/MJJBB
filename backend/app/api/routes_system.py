from __future__ import annotations

from fastapi import APIRouter, Depends, Response
from prometheus_client import CONTENT_TYPE_LATEST, generate_latest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.session import get_session
from app.runtime import get_runtime
from app.security.auth import current_user
from app.timeframes import now_ms

router = APIRouter(tags=["system"])


@router.get("/health")
async def health(session: AsyncSession = Depends(get_session)):
    """Liveness/readiness for Docker & load balancers. Reveals no sensitive detail."""
    db_ok = True
    try:
        await session.execute(text("SELECT 1"))
    except Exception:
        db_ok = False
    rt = get_runtime()
    fresh = sum(1 for q in rt.state.snapshot() if q["fresh"])
    return {"status": "ok" if db_ok else "degraded", "db": db_ok, "fresh_feeds": fresh, "ts": now_ms()}


@router.get("/metrics")
async def metrics():
    # Restrict at the reverse proxy / network level (see deploy/README).
    return Response(generate_latest(), media_type=CONTENT_TYPE_LATEST)


@router.get("/api/system/capabilities", dependencies=[Depends(current_user)])
async def capabilities():
    """What this build can and cannot do. The dashboard renders this verbatim so that nothing
    unbuilt is ever presented as working."""
    return {
        "phase": 1,
        "built": [
            "real-time market data (WebSocket + REST fallback)",
            "historical OHLCV storage with validation and gap detection",
            "multi-timeframe candles (native + verified resampling)",
            "order book liquidity metrics and trade-flow pressure",
            "cross-exchange price comparison",
            "market scanner with liquidity / spread / history / volatility filters",
            "Fear & Greed index ingestion with publication + ingestion timestamps",
            "deterministic risk engine with persisted kill switch and halts",
            "TOTP authentication, encrypted credentials, audit log",
        ],
        "not_built": {
            "technical_analysis_brain": "Phase 2",
            "predictive_ml_brain": "Phase 2",
            "regime_detection_brain": "Phase 2",
            "news_social_sentiment_nlp": "Phase 3",
            "order_book_ai": "Phase 3 (raw metrics are collected now)",
            "strategy_intelligence": "Phase 3",
            "backtesting_engine": "Phase 3",
            "paper_trading": "Phase 4",
            "master_decision_engine": "Phase 4",
            "reinforcement_learning_research": "Phase 5 (isolated, research only)",
            "live_execution": "Phase 6 (after paper-trading evidence and human approval)",
            "ai_assistant": "Phase 5",
            "notifications_reports": "Phase 4",
            "funding_rates_open_interest": "pending: derivatives endpoints are geo-restricted from the build server",
        },
        "trading_enabled": False,
    }
