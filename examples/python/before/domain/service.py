"""
文件名：service.py
作者：str1ct
修改日期：2026-12-19
描述：展示改动前业务层直接依赖旧基础设施模块。
"""

from infra import legacy as store

RESULT = store.VALUE
