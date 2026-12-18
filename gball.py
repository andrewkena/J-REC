"""Индикатор перегрузки: выбор осей и цвет по величине (без Qt, чтобы можно было проверять отдельно)."""

LEVELS = ((0.3, "#43a047"), (0.6, "#fbc02d"), (1.0, "#fb8c00"))      # зелёный / жёлтый / оранжевый
OVER = "#e53935"                                                      # от 1 g — красный


def level_color(mag):
    for limit, color in LEVELS:
        if mag < limit:
            return color
    return OVER


def ball_xy(x, y, z, h="y", v="x", sign_h=1.0, sign_v=1.0):
    """Какие оси датчика вывести по горизонтали и по вертикали шарика (и с каким знаком)."""
    vals = {"x": x, "y": y, "z": z}
    return vals.get(h, y) * sign_h, vals.get(v, x) * sign_v
