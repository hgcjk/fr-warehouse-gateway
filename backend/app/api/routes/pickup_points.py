"""自提点查询（Mondial Relay 测试凭证）。"""

from dataclasses import asdict
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query

from app.api.auth_deps import require_viewer
from app.api.deps import get_registry
from app.carriers.base import CarrierAdapter
from app.carriers.errors import PermanentError, RetryableError
from app.core.errors import error_responses
from app.schemas.pickup_points import PickupPointOut

router = APIRouter(tags=["pickup-points"])


@router.get(
    "/pickup-points",
    response_model=list[PickupPointOut],
    responses=error_responses(400, 401, 403, 404, 422, 503),
    dependencies=[Depends(require_viewer)],
    summary="Find pickup points near a postcode",
)
def list_pickup_points(
    registry: Annotated[dict[str, CarrierAdapter], Depends(get_registry)],
    carrier: Annotated[str, Query(description="渠道代码，如 mondial_relay")],
    postcode: Annotated[str, Query(description="邮编")],
    country: Annotated[str, Query(description="国家代码")] = "FR",
    limit: Annotated[int, Query(ge=1, le=30, description="最多返回网点数")] = 10,
) -> list[PickupPointOut]:
    adapter = registry.get(carrier)
    if adapter is None:
        raise HTTPException(
            status_code=404,
            detail={"code": "carrier_not_found", "message": f"未知渠道：{carrier}"},
        )
    try:
        points = adapter.find_pickup_points(postcode, country, limit)
    except NotImplementedError as exc:
        raise HTTPException(
            status_code=400,
            detail={
                "code": "pickup_points_not_supported",
                "message": f"渠道 {carrier} 暂不支持自提点查询",
            },
        ) from exc
    except PermanentError as exc:
        raise HTTPException(
            status_code=422,
            detail={
                "code": "pickup_points_rejected",
                "message": f"自提点查询失败：{exc.message}",
            },
        ) from exc
    except RetryableError as exc:
        raise HTTPException(
            status_code=503,
            detail={
                "code": "pickup_points_unavailable",
                "message": "自提点服务暂时不可用，请稍后重试",
            },
        ) from exc
    return [PickupPointOut(**asdict(point)) for point in points]
