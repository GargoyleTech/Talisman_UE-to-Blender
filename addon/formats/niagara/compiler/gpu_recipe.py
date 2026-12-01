"""Read and lower known Niagara shader variants for game-specific recipes."""


def attribute(name):
    return {"attribute": name}


def assign(name, value):
    return {"attribute": name, "value": value}
