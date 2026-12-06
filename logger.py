from datetime import datetime

class Color:
    RESET = "\033[0m"

    BOLD      = "\033[1m"
    DIM       = "\033[2m"
    ITALIC    = "\033[3m"
    UNDERLINE = "\033[4m"

    @staticmethod
    def rgb(r: int, g: int, b: int) -> str:
        return f"\033[38;2;{r};{g};{b}m"

    @staticmethod
    def hex(value: str) -> str:
        r, g, b = bytes.fromhex(value.lstrip("#"))
        return f"\033[38;2;{r};{g};{b}m"

    CYAN    = hex("#22D3EE")
    ORANGE  = hex("#FB923C")
    RED     = hex("#EF4444")
    GREEN   = hex("#4ADE80")
    YELLOW  = hex("#FACC15")
    BLUE    = hex("#60A5FA")
    PURPLE  = hex("#A78BFA")
    PINK    = hex("#F472B6")
    GRAY    = hex("#94A3B8")
    WHITE   = hex("#FFFFFF")

    @staticmethod
    def background(r: int, g: int, b: int) -> str:
        return f"\033[48;2;{r};{g};{b}m"

    @staticmethod
    def paint(text: object, *styles: str) -> str:
        return "".join(styles) + str(text) + Color.RESET


class Logger:
    def __init__(self, timestamps: bool = False):
        self.timestamps = timestamps

        self.info_color = Color.GRAY
        self.success_color = Color.GREEN
        self.warning_color = Color.YELLOW
        self.error_color = Color.RED
        self.debug_color = Color.PURPLE
        self.build_color = Color.BLUE

    def log(
        self,
        *message: object,
        prefix: str | None=None,
        time: bool=False,
        color: str = Color.WHITE
    ) -> None:
        msg = ""

        if time:
            msg += datetime.now().strftime("[%H:%M:%S] ")

        if prefix is not None:
            msg += Color.paint(f"[{prefix}]", color, Color.BOLD)

        print(msg, *message)

    def info(self, *message: object) -> None:
        self.log(*message, prefix="INFO", color=self.info_color, time=self.timestamps)

    def success(self, *message: object) -> None:
        self.log(*message, prefix="SUCCESS", color=self.success_color, time=self.timestamps)

    def warning(self, *message: object) -> None:
        self.log(*message, prefix="WARNING", color=self.warning_color, time=self.timestamps)

    def error(self, *message: object, exit=True) -> None:
        self.log(*message, prefix="ERROR", color=self.error_color, time=self.timestamps)
        if exit: raise SystemExit(1)

    def debug(self, *message: object) -> None:
        self.log(*message, prefix="DEBUG", color=self.debug_color, time=self.timestamps)

    def build(self, *message: object, num: int | None, denom: int | None=None) -> None:
        self.log(*message, prefix=("BUILD" if None in (num, denom) else f"{num}/{denom}"), color=self.build_color, time=self.timestamps)


log = Logger()