"""Lower the Rebirth CPU VM's spherical volumetric fog probe."""

from .particle_vm_lower import VectorVMLoweringError


PROBE_CLASS = "/Script/EndGame.EndNDIVolumetricFogProbe"
OWNER = "System.VFX Volumetric Fog Probe"
ATTRIBUTES = {
    "position": ".niagara_fog_position",
    "radius": ".niagara_fog_radius",
    "density": ".niagara_fog_density",
    "albedo": ".niagara_fog_albedo",
}
TYPES = {"position": "FLOAT_VECTOR", "radius": "FLOAT", "density": "FLOAT", "albedo": "FLOAT_VECTOR"}
LIMITATION = "Spherical fog preview. Unreal tone mapping and overlapping probe blending are approximated."


def uses_fog_probe(entry, scripts):
    if not any(row["classPath"] == PROBE_CLASS for row in entry.get("data_interfaces", ())):
        return False
    return all(any(var["name"] == OWNER and var["type_fingerprint"] == "97e0123d"
                   for var in vm["store"]["variables"]) for vm in scripts)


def callbacks(handle, fields):
    def update(args, _component):
        # From the registered Niagara function signature: handle, flags,
        # visibility, radius, half extent, albedo, albedo basis, density,
        # tone radius, tone extent, position and rotation follow the DI input.
        if args[2] != 0:
            raise VectorVMLoweringError("Unsupported volumetric fog probe parameter flags")

        def op(name, *values):
            return {"op": name, "args": list(values)}

        fields.update({
            ATTRIBUTES["position"]: op("combine", op("mul", args[18], .01),
                                       op("mul", args[19], -.01), op("mul", args[20], .01)),
            ATTRIBUTES["radius"]: op("mul", args[4], .01),
            ATTRIBUTES["density"]: op("mul", args[3], args[13]),
            ATTRIBUTES["albedo"]: op("combine", *args[8:11]),
        })
        return args[1]

    return {
        ("Create", OWNER): (lambda _args, _component: handle, ("int", "float"), ("int",)),
        ("Update Parameter", OWNER): (update, ("int", "int", "int") + ("float",) * 22, ("int",)),
    }


def preview_renderer():
    return {"kind": "fog_probe", **{f"{name}_attribute": attribute for name, attribute in ATTRIBUTES.items()}}
