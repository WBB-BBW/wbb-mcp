"""Deterministic master-contour expansion, not raster tracing or live repeat objects."""

import math

from .vector_models import VectorScene


def expand_repeats(scene: VectorScene):
    value = scene.model_dump(mode="json")
    mapping = []
    for obj in value["objects"]:
        expanded = []
        for shape in obj["shapes"]:
            repeat = shape.get("radial_repeat")
            if not repeat:
                expanded.append(shape)
                continue
            if len(shape["id"]) > 56:
                raise ValueError("Repeated master ID must be at most 56 characters")
            if len(expanded) + repeat["count"] > 200:
                raise ValueError("Expanded pattern exceeds object shape limit")
            for index in range(repeat["count"]):
                import copy

                item = copy.deepcopy(shape)
                angle = repeat["start_angle"] + index * 360 / repeat["count"]
                radians = math.radians(angle)
                cosine, sine = math.cos(radians), math.sin(radians)
                cx, cy = repeat["center"]

                def rotate(pair):
                    x, y = pair[0] - cx, pair[1] - cy
                    if repeat.get("mirror_alternate") and index % 2:
                        y = -y
                    return [cx + x * cosine - y * sine, cy + x * sine + y * cosine]

                for path in item["paths"]:
                    for point in path["points"]:
                        for key in ("anchor", "left", "right"):
                            if point[key] is not None:
                                point[key] = rotate(point[key])
                if item["gradient"]:
                    item["gradient"]["origin"] = rotate(item["gradient"]["origin"])
                    item["gradient"]["angle"] = (
                        item["gradient"]["angle"] + angle + 180
                    ) % 360 - 180
                item["radial_repeat"] = None
                item["id"] = f"{shape['id']}-r{index:02}"
                expanded.append(item)
                mapping.append(
                    dict(
                        object_id=obj["id"],
                        master_id=shape["id"],
                        instance_id=item["id"],
                        index=index,
                        angle=angle,
                        center=repeat["center"],
                        count=repeat["count"],
                        mirrored=bool(repeat.get("mirror_alternate") and index % 2),
                    )
                )
        obj["shapes"] = expanded
    # Revalidate generated IDs, finite/bounded coordinates and expanded anchor limits.
    return VectorScene.model_validate(value), mapping
