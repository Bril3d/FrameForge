from __future__ import annotations

from collections.abc import AsyncIterator, Iterator, Sequence
from typing import Any

from langchain_core.runnables import RunnableConfig
from langgraph.checkpoint.base import (
    WRITES_IDX_MAP,
    BaseCheckpointSaver,
    ChannelVersions,
    Checkpoint,
    CheckpointMetadata,
    CheckpointTuple,
    get_checkpoint_id,
    get_checkpoint_metadata,
)
from sqlalchemy import delete, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.infrastructure.models import (
    WorkflowCheckpoint,
    WorkflowCheckpointBlob,
    WorkflowCheckpointWrite,
)


class PostgresWorkflowCheckpointSaver(BaseCheckpointSaver[str]):
    """Async PostgreSQL-backed LangGraph checkpointer using SQLAlchemy sessions."""

    def __init__(self, session_factory: async_sessionmaker[AsyncSession]) -> None:
        super().__init__()
        self._session_factory = session_factory

    def get_tuple(self, config: RunnableConfig) -> CheckpointTuple | None:
        raise NotImplementedError("Use async LangGraph methods (`aget_tuple`, `ainvoke`).")

    def list(
        self,
        config: RunnableConfig | None,
        *,
        filter: dict[str, Any] | None = None,
        before: RunnableConfig | None = None,
        limit: int | None = None,
    ) -> Iterator[CheckpointTuple]:
        raise NotImplementedError("Use async LangGraph methods (`alist`, `aget_state_history`).")

    def put(
        self,
        config: RunnableConfig,
        checkpoint: Checkpoint,
        metadata: CheckpointMetadata,
        new_versions: ChannelVersions,
    ) -> RunnableConfig:
        raise NotImplementedError("Use async LangGraph methods (`aput`, `ainvoke`).")

    def put_writes(
        self,
        config: RunnableConfig,
        writes: Sequence[tuple[str, Any]],
        task_id: str,
        task_path: str = "",
    ) -> None:
        raise NotImplementedError("Use async LangGraph methods (`aput_writes`, `ainvoke`).")

    async def _load_channel_values(
        self,
        session: AsyncSession,
        *,
        thread_id: str,
        checkpoint_ns: str,
        versions: ChannelVersions,
    ) -> dict[str, Any]:
        if not versions:
            return {}
        stmt = select(WorkflowCheckpointBlob).where(
            WorkflowCheckpointBlob.thread_id == thread_id,
            WorkflowCheckpointBlob.checkpoint_ns == checkpoint_ns,
            WorkflowCheckpointBlob.channel.in_(list(versions.keys())),
        )
        rows = (await session.execute(stmt)).scalars().all()
        by_key = {(row.channel, row.version): row for row in rows}
        channel_values: dict[str, Any] = {}
        for channel, version in versions.items():
            blob = by_key.get((channel, str(version)))
            if blob is not None and blob.blob_type != "empty":
                channel_values[channel] = self.serde.loads_typed((blob.blob_type, blob.blob_data))
        return channel_values

    async def _load_pending_writes(
        self,
        session: AsyncSession,
        *,
        thread_id: str,
        checkpoint_ns: str,
        checkpoint_id: str,
    ) -> list[tuple[str, str, Any]]:
        stmt = (
            select(WorkflowCheckpointWrite)
            .where(
                WorkflowCheckpointWrite.thread_id == thread_id,
                WorkflowCheckpointWrite.checkpoint_ns == checkpoint_ns,
                WorkflowCheckpointWrite.checkpoint_id == checkpoint_id,
            )
            .order_by(WorkflowCheckpointWrite.idx.asc())
        )
        rows = (await session.execute(stmt)).scalars().all()
        return [
            (
                row.task_id,
                row.channel,
                self.serde.loads_typed((row.value_type, row.value_blob)),
            )
            for row in rows
        ]

    async def aget_tuple(self, config: RunnableConfig) -> CheckpointTuple | None:
        """Fetch either an explicit checkpoint_id or the latest checkpoint for a thread."""
        thread_id = str(config["configurable"]["thread_id"])
        checkpoint_ns = str(config["configurable"].get("checkpoint_ns", ""))
        checkpoint_id = get_checkpoint_id(config)

        async with self._session_factory() as session:
            stmt = select(WorkflowCheckpoint).where(
                WorkflowCheckpoint.thread_id == thread_id,
                WorkflowCheckpoint.checkpoint_ns == checkpoint_ns,
            )
            if checkpoint_id:
                stmt = stmt.where(WorkflowCheckpoint.checkpoint_id == str(checkpoint_id))
            else:
                stmt = stmt.order_by(
                    WorkflowCheckpoint.created_at.desc(),
                    WorkflowCheckpoint.checkpoint_id.desc(),
                ).limit(1)
            row = (await session.execute(stmt)).scalar_one_or_none()
            if row is None:
                return None

            raw_cp: Checkpoint = self.serde.loads_typed((row.checkpoint_type, row.checkpoint_blob))
            channel_values = await self._load_channel_values(
                session,
                thread_id=thread_id,
                checkpoint_ns=checkpoint_ns,
                versions=raw_cp["channel_versions"],
            )
            metadata: CheckpointMetadata = self.serde.loads_typed(
                (row.metadata_type, row.metadata_blob)
            )
            writes = await self._load_pending_writes(
                session,
                thread_id=thread_id,
                checkpoint_ns=checkpoint_ns,
                checkpoint_id=row.checkpoint_id,
            )
            resolved_config: RunnableConfig = {
                "configurable": {
                    "thread_id": thread_id,
                    "checkpoint_ns": checkpoint_ns,
                    "checkpoint_id": row.checkpoint_id,
                }
            }
            parent_config: RunnableConfig | None = (
                {
                    "configurable": {
                        "thread_id": thread_id,
                        "checkpoint_ns": checkpoint_ns,
                        "checkpoint_id": row.parent_checkpoint_id,
                    }
                }
                if row.parent_checkpoint_id
                else None
            )
            return CheckpointTuple(
                config=resolved_config,
                checkpoint={**raw_cp, "channel_values": channel_values},
                metadata=metadata,
                parent_config=parent_config,
                pending_writes=writes,
            )

    async def alist(
        self,
        config: RunnableConfig | None,
        *,
        filter: dict[str, Any] | None = None,
        before: RunnableConfig | None = None,
        limit: int | None = None,
    ) -> AsyncIterator[CheckpointTuple]:
        """Yield checkpoints matching optional thread/before/limit criteria."""
        async with self._session_factory() as session:
            stmt = select(WorkflowCheckpoint).order_by(
                WorkflowCheckpoint.created_at.desc(),
                WorkflowCheckpoint.checkpoint_id.desc(),
            )
            if config:
                thread_id = config["configurable"].get("thread_id")
                checkpoint_ns = config["configurable"].get("checkpoint_ns")
                if thread_id is not None:
                    stmt = stmt.where(WorkflowCheckpoint.thread_id == str(thread_id))
                if checkpoint_ns is not None:
                    stmt = stmt.where(WorkflowCheckpoint.checkpoint_ns == str(checkpoint_ns))
            if before and (before_id := get_checkpoint_id(before)):
                stmt = stmt.where(WorkflowCheckpoint.checkpoint_id < str(before_id))
            if limit is not None:
                stmt = stmt.limit(max(1, limit))

            rows = (await session.execute(stmt)).scalars().all()
            for row in rows:
                metadata: CheckpointMetadata = self.serde.loads_typed(
                    (row.metadata_type, row.metadata_blob)
                )
                if filter and any(metadata.get(k) != v for k, v in filter.items()):
                    continue
                raw_cp: Checkpoint = self.serde.loads_typed(
                    (row.checkpoint_type, row.checkpoint_blob)
                )
                channel_values = await self._load_channel_values(
                    session,
                    thread_id=row.thread_id,
                    checkpoint_ns=row.checkpoint_ns,
                    versions=raw_cp["channel_versions"],
                )
                writes = await self._load_pending_writes(
                    session,
                    thread_id=row.thread_id,
                    checkpoint_ns=row.checkpoint_ns,
                    checkpoint_id=row.checkpoint_id,
                )
                yield CheckpointTuple(
                    config={
                        "configurable": {
                            "thread_id": row.thread_id,
                            "checkpoint_ns": row.checkpoint_ns,
                            "checkpoint_id": row.checkpoint_id,
                        }
                    },
                    checkpoint={**raw_cp, "channel_values": channel_values},
                    metadata=metadata,
                    parent_config=(
                        {
                            "configurable": {
                                "thread_id": row.thread_id,
                                "checkpoint_ns": row.checkpoint_ns,
                                "checkpoint_id": row.parent_checkpoint_id,
                            }
                        }
                        if row.parent_checkpoint_id
                        else None
                    ),
                    pending_writes=writes,
                )

    async def aput(
        self,
        config: RunnableConfig,
        checkpoint: Checkpoint,
        metadata: CheckpointMetadata,
        new_versions: ChannelVersions,
    ) -> RunnableConfig:
        """Persist checkpoint state and updated channel blobs into PostgreSQL."""
        thread_id = str(config["configurable"]["thread_id"])
        checkpoint_ns = str(config["configurable"].get("checkpoint_ns", ""))
        parent_checkpoint_id = config["configurable"].get("checkpoint_id")

        cp_copy = checkpoint.copy()
        values: dict[str, Any] = cp_copy.pop("channel_values")  # type: ignore[misc]
        cp_type, cp_blob = self.serde.dumps_typed(cp_copy)
        meta_type, meta_blob = self.serde.dumps_typed(get_checkpoint_metadata(config, metadata))

        async with self._session_factory() as session:
            for channel, version in new_versions.items():
                if channel in values:
                    b_type, b_data = self.serde.dumps_typed(values[channel])
                else:
                    b_type, b_data = "empty", b""
                blob_stmt = (
                    pg_insert(WorkflowCheckpointBlob)
                    .values(
                        thread_id=thread_id,
                        checkpoint_ns=checkpoint_ns,
                        channel=str(channel),
                        version=str(version),
                        blob_type=b_type,
                        blob_data=b_data,
                    )
                    .on_conflict_do_update(
                        index_elements=["thread_id", "checkpoint_ns", "channel", "version"],
                        set_={"blob_type": b_type, "blob_data": b_data},
                    )
                )
                await session.execute(blob_stmt)

            cp_stmt = (
                pg_insert(WorkflowCheckpoint)
                .values(
                    thread_id=thread_id,
                    checkpoint_ns=checkpoint_ns,
                    checkpoint_id=str(checkpoint["id"]),
                    parent_checkpoint_id=str(parent_checkpoint_id)
                    if parent_checkpoint_id
                    else None,
                    checkpoint_type=cp_type,
                    checkpoint_blob=cp_blob,
                    metadata_type=meta_type,
                    metadata_blob=meta_blob,
                )
                .on_conflict_do_update(
                    index_elements=["thread_id", "checkpoint_ns", "checkpoint_id"],
                    set_={
                        "parent_checkpoint_id": str(parent_checkpoint_id)
                        if parent_checkpoint_id
                        else None,
                        "checkpoint_type": cp_type,
                        "checkpoint_blob": cp_blob,
                        "metadata_type": meta_type,
                        "metadata_blob": meta_blob,
                    },
                )
            )
            await session.execute(cp_stmt)
            await session.commit()

        return {
            "configurable": {
                "thread_id": thread_id,
                "checkpoint_ns": checkpoint_ns,
                "checkpoint_id": str(checkpoint["id"]),
            }
        }

    async def aput_writes(
        self,
        config: RunnableConfig,
        writes: Sequence[tuple[str, Any]],
        task_id: str,
        task_path: str = "",
    ) -> None:
        """Persist intermediate task writes linked to a checkpoint in PostgreSQL."""
        thread_id = str(config["configurable"]["thread_id"])
        checkpoint_ns = str(config["configurable"].get("checkpoint_ns", ""))
        checkpoint_id = str(config["configurable"]["checkpoint_id"])

        async with self._session_factory() as session:
            for seq_idx, (channel, value) in enumerate(writes):
                mapped_idx = WRITES_IDX_MAP.get(channel, seq_idx)
                v_type, v_blob = self.serde.dumps_typed(value)
                stmt = pg_insert(WorkflowCheckpointWrite).values(
                    thread_id=thread_id,
                    checkpoint_ns=checkpoint_ns,
                    checkpoint_id=checkpoint_id,
                    task_id=str(task_id),
                    idx=int(mapped_idx),
                    channel=str(channel),
                    value_type=v_type,
                    value_blob=v_blob,
                    task_path=task_path,
                )
                if mapped_idx >= 0:
                    stmt = stmt.on_conflict_do_nothing(
                        index_elements=[
                            "thread_id",
                            "checkpoint_ns",
                            "checkpoint_id",
                            "task_id",
                            "idx",
                        ]
                    )
                else:
                    stmt = stmt.on_conflict_do_update(
                        index_elements=[
                            "thread_id",
                            "checkpoint_ns",
                            "checkpoint_id",
                            "task_id",
                            "idx",
                        ],
                        set_={
                            "channel": str(channel),
                            "value_type": v_type,
                            "value_blob": v_blob,
                            "task_path": task_path,
                        },
                    )
                await session.execute(stmt)
            await session.commit()

    async def adelete_thread(self, thread_id: str) -> None:
        """Delete all persisted checkpoints and blobs for a workflow thread."""
        async with self._session_factory() as session:
            await session.execute(
                delete(WorkflowCheckpointWrite).where(
                    WorkflowCheckpointWrite.thread_id == str(thread_id)
                )
            )
            await session.execute(
                delete(WorkflowCheckpointBlob).where(
                    WorkflowCheckpointBlob.thread_id == str(thread_id)
                )
            )
            await session.execute(
                delete(WorkflowCheckpoint).where(WorkflowCheckpoint.thread_id == str(thread_id))
            )
            await session.commit()
