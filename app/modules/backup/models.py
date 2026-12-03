"""备份与基线模块（P1）：快照与变更集模型复用 deploy.models，此处仅占位扩展。"""
from __future__ import annotations

# 快照(snapshot)与变更集(change_set)定义在 deploy.models，属同一数据域。
# 备份中心是这两个模型的另一个视图，避免重复建表。
