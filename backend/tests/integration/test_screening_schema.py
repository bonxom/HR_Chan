import pytest
from sqlalchemy import text

pytestmark = pytest.mark.database


async def test_screening_schema_is_additive_and_bounded(session_factory):
    async with session_factory() as session:
        columns = (
            await session.execute(
                text(
                    "SELECT table_name, column_name, data_type, is_nullable "
                    "FROM information_schema.columns "
                    "WHERE table_name IN ('applications','criteria')"
                )
            )
        ).all()
        by_key = {(row.table_name, row.column_name): row for row in columns}
        assert ("criteria", "min_score") in by_key
        assert by_key["criteria", "min_score"].is_nullable == "YES"
        for name in (
            "ai_result",
            "ai_attempt_count",
            "ai_next_attempt_at",
            "ai_claim_token",
            "ai_claim_expires_at",
        ):
            assert ("applications", name) in by_key
        constraints = " ".join(
            (
                await session.scalars(
                    text(
                        "SELECT pg_get_constraintdef(oid) FROM pg_constraint WHERE conrelid IN "
                        "('applications'::regclass,'criteria'::regclass)"
                    )
                )
            ).all()
        )
        assert "ai_attempt_count" in constraints
        assert "ai_claim_token" in constraints
        assert "min_score" in constraints
