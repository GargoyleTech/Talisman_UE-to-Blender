"""Native compositor stage construction for Rebirth SDR and volume LUT sampling."""
from ...language import strings

import math
from dataclasses import dataclass
import bpy

CONFIG = {"input_exposure_ev": 0.0, "lens_vignette_intensity": 0.0, "lens_vignette_correction": 1.0, "brightness_interpolation": 0.0, "lut_columns": 32}

class E:
    """Scalar expression that lowers to native compositor Math nodes."""
    __slots__ = ("op", "args")

    def __init__(self, op, *args):
        self.op, self.args = op, args

    def __hash__(self): return hash((self.op, self.args))
    def __eq__(self, other):
        return isinstance(other, E) and self.op == other.op and self.args == other.args

    def __add__(self, x): return E("ADD", self, x)
    def __radd__(self, x): return E("ADD", x, self)
    def __sub__(self, x): return E("SUBTRACT", self, x)
    def __rsub__(self, x): return E("SUBTRACT", x, self)
    def __mul__(self, x): return E("MULTIPLY", self, x)
    def __rmul__(self, x): return E("MULTIPLY", x, self)
    def __truediv__(self, x): return E("DIVIDE", self, x)
    def __rtruediv__(self, x): return E("DIVIDE", x, self)
    def __neg__(self): return self * -1.0
    def __pow__(self, x): return E("POWER", self, x)
    def __rpow__(self, x): return E("POWER", x, self)


def var(name): return E("var", name)
def mx(a, b): return E("MAXIMUM", a, b)
def mn(a, b): return E("MINIMUM", a, b)
def clamp(x, a, b): return E("clamp", x, a, b)
def sat(x): return clamp(x, 0.0, 1.0)
def abs_e(x): return E("ABSOLUTE", x)
def floor(x): return E("FLOOR", x)
def log(x, base): return E("LOGARITHM", mx(x, 1e-12), base)
def less(a, b): return E("LESS_THAN", a, b)
def greater(a, b): return E("GREATER_THAN", a, b)
def madd(a, b, c): return E("MULTIPLY_ADD", a, b, c)
def mix(a, b, t): return E("mix_float", a, b, t)
def choose(t, yes, no): return mix(no, yes, t)
def rgb(x): return tuple(E("channel", x, i) for i in range(3))
def alpha(x): return E("channel", x, 3)
def color(channels, a=1.0): return E("color", *channels, a)
def dot(a, b): return sum(x * y for x, y in zip(a, b))
def transform(matrix, v): return tuple(dot(row, v) for row in matrix)


def pq_encode(x, captured=False):
    m1, m2, c1, c2, c3 = ((.159302, 78.8438, .835938, 18.8516, 18.6875)
                          if captured else (2610/16384, 2523/32, 3424/4096,
                                            2413/128, 2392/128))
    p = sat(x) ** m1
    return sat((madd(c2, p, c1) / madd(c3, p, 1.0)) ** m2)


def pq_decode(x):
    p = sat(x) ** (32/2523)
    return (mx(p - 3424/4096, 0.0) / mx(2413/128 - (2392/128)*p, 1e-8)) ** (16384/2610)


def srgb_encode(x):
    x = mx(x, 0.0)
    return choose(less(x, .0031308), x*12.92, 1.055*x**(1/2.4) - .055)


def srgb_decode(x):
    x = mx(x, 0.0)
    return choose(less(x, .04045), x/12.92, madd(x, 1/1.055, .055/1.055)**2.4)


def sample_volume(image, coords, columns):
    """32^3 trilinear sampling; algebra cancels the shader's center bias."""
    x, y, z = (clamp(c*31.0, 0.0, 31.0) for c in coords)
    lo, hi = floor(z), mn(floor(z)+1.0, 31.0)
    rows = math.ceil(32/columns)

    def at(layer):
        if columns == 32:
            u = madd(layer, 1.0/32.0, (x+.5)/1024.0)
            v = madd(y, -1.0/32.0, 1.0-.5/32.0)
        else:
            row = floor(layer/columns)
            col = layer-row*columns
            u = (madd(col, 32.0, x)+.5)/(columns*32.0)
            v = 1.0-(madd(row, 32.0, y)+.5)/(rows*32.0)
        return E("sample", image, u, v)

    return rgb(E("mix_color", at(lo), at(hi), z-lo))


@dataclass
class Port:
    name: str
    default: float = 0.0
    low: float = -1e6
    high: float = 1e6
    description: str = ""
    kind: str = "FLOAT"


@dataclass
class Stage:
    name: str
    inputs: list
    outputs: dict


def stages(config):
    source = var("Image")
    a = sat(alpha(source))
    gain = 2.0**clamp(var("Input Exposure (EV)"), -32, 32)
    # Unpremultiplication and exposure share one scale across RGB. Keep the
    # original small-alpha guard; native Alpha Convert uses a different cutoff.
    scale = choose(greater(a, 1e-8), gain/mx(a, 1e-8), 0.0)
    adapter = Stage("00 Render exposure adapter", [Port("Image", kind="COLOR"),
        Port("Input Exposure (EV)", config["input_exposure_ev"], -32, 32,
             "Blender input scaling only. Effective gain = 2^EV; not game ExposureBias.")],
        {"Straight image": color(tuple(c*scale for c in rgb(source)), a)})

    tx, ty, tz = rgb(var("Vignette XYZ"))
    z = tz/mx(var("LensVignetteCorrection"), .001)
    ratio = z*z/mx(madd(tx, tx, madd(ty, ty, z*z)), .00001)
    vignette = madd(ratio*ratio-1.0, var("LensVignetteIntensity"), 1.0)
    pq_scale = vignette*.01
    # Glare intensity is zero for this requested path. PQ scale is shader code,
    # not a film/exposure setting. Keep its captured decimal coefficients.
    q = tuple(pq_encode(mn(c, 64512.0)*pq_scale, captured=True)
              for c in rgb(var("Straight image")))
    pre = Stage("01 Lens vignette and PQ", [Port("Straight image", kind="COLOR"),
        Port("Vignette XYZ", kind="COLOR", description=strings.MESSAGE_VIGNETTE_COORDINATE_FALLBACK),
        Port("LensVignetteIntensity", config["lens_vignette_intensity"], 0, 1,
             "VignetteContext.x; not the separate legacy VignetteIntensity property."),
        Port("LensVignetteCorrection", config["lens_vignette_correction"], 0, 10,
             "VignetteContext.y. Shader divides varying Z by max(value, 0.001).")],
        {"PQ": color(q, alpha(var("Straight image")))})

    def lookup(image, values):
        return sample_volume(image, values, config["lut_columns"])
    first = lookup(var("LUT atlas"), rgb(var("PQ")))
    lut = Stage("02 First game LUT", [Port("PQ", kind="COLOR"), Port("LUT atlas", kind="COLOR")],
                {"BT2020 PQ": color(first, alpha(var("PQ")))})

    strength = sat(var("BrightnessInterpolation"))
    brightness_power = madd(strength, -.292893, 1.0)
    corrected = []
    for c in rgb(var("BT2020 PQ")):
        # Preserve the bypass: decoding/re-encoding even at zero changes values.
        p = sat(c)**.0126833
        linear = mx((p-.835938)/madd(-18.6875, p, 18.8516), 0.0)**6.27739
        boosted = sat(linear*10.0)**brightness_power*.1
        corrected.append(choose(greater(strength, 0.0), pq_encode(boosted, captured=True), c))
    second = lookup(var("Output LUT atlas"), corrected)
    display = Stage("03 Brightness and output LUT", [Port("BT2020 PQ", kind="COLOR"),
        Port("Output LUT atlas", kind="COLOR"),
        Port("BrightnessInterpolation", config["brightness_interpolation"], 0, 1,
             "DeviceCorrectorContext.x. Recovered menu setter multiplies its setting by 0.1.")],
        {"Encoded sRGB": color(second, alpha(var("BT2020 PQ")))})

    a = sat(alpha(var("Encoded sRGB")))
    encoded = rgb(var("Encoded sRGB"))
    final = Stage("04 Blender output", [Port("Encoded sRGB", kind="COLOR")],
        {"Image": color(tuple(srgb_decode(c)*a for c in encoded), a),
         "Encoded sRGB": color(tuple(c*a for c in encoded), a)})
    return [adapter, pre, lut, display, final]


def connect(tree, socket, value):
    if isinstance(value, (int, float, tuple, list)):
        socket.default_value = value
    else:
        tree.links.new(value, socket)


class NativeEmitter:
    def __init__(self, definition):
        self.tree = bpy.data.node_groups.new("Rebirth / "+definition.name, "CompositorNodeTree")
        for p in definition.inputs:
            s = self.tree.interface.new_socket(name=p.name, in_out="INPUT",
                socket_type="NodeSocketColor" if p.kind == "COLOR" else "NodeSocketFloat")
            s.description = p.description
            if p.kind == "COLOR":
                s.default_value = (0, 0, 0, 1)
            else:
                s.default_value = p.default
                s.min_value, s.max_value = p.low, p.high
        for name in definition.outputs:
            self.tree.interface.new_socket(name=name, in_out="OUTPUT", socket_type="NodeSocketColor")
        self.input = self.tree.nodes.new("NodeGroupInput")
        self.cache, self.splits = {}, {}
        # Count distinct DAG consumers before lowering. A clamp may be folded
        # into Math.use_clamp only if nobody also needs the unclamped result.
        self.uses = {}

        def count_uses(expr):
            if not isinstance(expr, E):
                return
            count = self.uses.get(expr, 0)
            self.uses[expr] = count+1
            if count == 0:
                for arg in expr.args:
                    count_uses(arg)

        for expr in definition.outputs.values():
            count_uses(expr)
        output = self.tree.nodes.new("NodeGroupOutput")
        for name, expr in definition.outputs.items():
            connect(self.tree, output.inputs[name], self.emit(expr))
        arrange(self.tree)

    def new(self, kind, label):
        n = self.tree.nodes.new(kind)
        n.label = label
        n.width = 180
        return n

    def emit_math(self, op, args, clamp_result=False):
        n = self.new("ShaderNodeMath", op.replace("_", " ").title())
        n.operation, n.use_clamp = op, clamp_result
        sockets = [s for s in n.inputs if not s.is_unavailable]
        for socket, value in zip(sockets, args):
            connect(self.tree, socket, self.emit(value))
        return n.outputs["Value"]

    def emit(self, expr):
        if not isinstance(expr, E):
            return float(expr)
        if expr in self.cache:
            return self.cache[expr]
        op, args = expr.op, expr.args
        if op == "var":
            result = self.input.outputs[args[0]]
        elif op == "channel":
            source, index = args
            if source not in self.splits:
                n = self.new("CompositorNodeSeparateColor", "Straight RGB / alpha")
                n.mode = "RGB"
                connect(self.tree, n.inputs["Image"], self.emit(source))
                self.splits[source] = n
            result = self.splits[source].outputs[("Red", "Green", "Blue", "Alpha")[index]]
        elif op == "color":
            n = self.new("CompositorNodeCombineColor", "Combine RGBA")
            n.mode = "RGB"
            for name, value in zip(("Red", "Green", "Blue", "Alpha"), args):
                connect(self.tree, n.inputs[name], self.emit(value))
            result = n.outputs["Image"]
        elif op == "clamp":
            x, low, high = args
            math_ops = {"ADD", "SUBTRACT", "MULTIPLY", "DIVIDE", "POWER", "MULTIPLY_ADD"}
            if (low == 0 and high == 1 and isinstance(x, E)
                    and x.op in math_ops and self.uses[x] == 1):
                result = self.emit_math(x.op, x.args, clamp_result=True)
            else:
                n = self.new("ShaderNodeClamp", "Clamp to bounds")
                n.clamp_type = "MINMAX"
                for name, value in zip(("Value", "Min", "Max"), args):
                    connect(self.tree, n.inputs[name], self.emit(value))
                result = n.outputs["Result"]
        elif op == "sample":
            image, u, v = args
            uv = self.new("ShaderNodeCombineXYZ", "LUT UV; coverage 1")
            connect(self.tree, uv.inputs["X"], self.emit(u))
            connect(self.tree, uv.inputs["Y"], self.emit(v))
            uv.inputs["Z"].default_value = 1.0
            n = self.new("CompositorNodeMapUV", "Raw bilinear slice sample")
            n.inputs["Interpolation"].default_value = "Bilinear"
            n.inputs["Extension X"].default_value = "Extend"
            n.inputs["Extension Y"].default_value = "Extend"
            connect(self.tree, n.inputs["Image"], self.emit(image))
            connect(self.tree, n.inputs["UV"], uv.outputs["Vector"])
            result = n.outputs["Image"]
        elif op in {"mix_color", "mix_float"}:
            a, b, factor = args
            is_color = op == "mix_color"
            n = self.new("ShaderNodeMix", "Interpolate adjacent blue slices" if is_color else "Linear mix / branch select")
            n.data_type = "RGBA" if is_color else "FLOAT"
            n.blend_type, n.clamp_result, n.clamp_factor = "MIX", False, False
            suffix = "Color" if is_color else "Float"
            for identifier, value in (("Factor_Float", factor), ("A_"+suffix, a), ("B_"+suffix, b)):
                connect(self.tree, next(s for s in n.inputs if s.identifier == identifier), self.emit(value))
            result = next(s for s in n.outputs if s.identifier == "Result_"+suffix)
        else:
            result = self.emit_math(op, args)
        self.cache[expr] = result
        return result


def arrange(tree):
    incoming = {n: [] for n in tree.nodes}
    for link in tree.links:
        incoming[link.to_node].append(link.from_node)
    depths = {}

    def depth(n):
        if n not in depths:
            depths[n] = 0 if not incoming[n] else 1+max(depth(p) for p in incoming[n])
        return depths[n]

    rows = {}
    for n in tree.nodes:
        d = depth(n)
        row = rows.get(d, 0)
        rows[d] = row+1
        n.location = (d*220, -row*160)
        n.hide = n.bl_idname == "ShaderNodeMath"


