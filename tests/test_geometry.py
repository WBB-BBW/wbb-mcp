import math

import pytest
from pydantic import ValidationError

from conversation_skills_mcp.geometry import signed_area
from conversation_skills_mcp.vector_models import Contour, Shape


def test_true_cubic_area_is_not_anchor_polygon_area():
    # Three collinear anchors enclose area through genuine curved handles.
    path = Contour(
        points=[
            dict(anchor=[0, 0], right=[0, -10]),
            dict(anchor=[10, 0], left=[10, -10]),
            dict(anchor=[5, 0]),
        ]
    )
    assert math.isclose(signed_area(path.points), 60)
    Shape(id="curved", fill="#ffffff", paths=[path])
    straight = dict(
        points=[dict(anchor=[0, 0]), dict(anchor=[10, 0]), dict(anchor=[5, 0])]
    )
    with pytest.raises(ValidationError, match="degenerate"):
        Shape(id="bad", fill="#ffffff", paths=[straight])
    # Same contour can be a legitimate closed stroke, with no filled area.
    Shape(id="stroke", stroke="#000000", paths=[straight])
    bow = dict(points=[dict(anchor=p) for p in [(0, 0), (10, 10), (0, 10), (10, 0)]])
    with pytest.raises(ValidationError, match="degenerate"):
        Shape(id="bow", fill="#ffffff", paths=[bow])
