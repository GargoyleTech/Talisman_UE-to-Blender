"""Construct editable Niagara emitter programs from lowered particle phases."""


def particle_slots(layout):
    return {(entry["scalar"], entry["component"]): "Niagara." + entry["attribute_lane"]
            for entry in layout["lanes"]}
