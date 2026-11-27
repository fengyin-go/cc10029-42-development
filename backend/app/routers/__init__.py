"""业务路由汇总：专用受控路由先行注册，通用资源路由兜底。"""
from __future__ import annotations

from app.routers import resource, review_check

# review_check 含 /api/review-check/... 固定前缀，先于通用 /api/{module} 注册，
# 避免动态路径抢先匹配受控接口。
ROUTERS = [review_check, resource]
