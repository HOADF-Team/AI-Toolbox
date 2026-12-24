"""Regression coverage for Pillow CVE-2026-137940.

The upstream fix prevents a native integer divide trap for INT32_MIN / -1
and INT32_MIN % -1 in ImageMath mode-I operations.
"""

from PIL import Image, ImageMath, __version__


def main() -> None:
    assert __version__ == "13.1.0.dev0", __version__

    minimum = Image.new("I", (1, 1), -(2**31))
    minus_one = Image.new("I", (1, 1), -1)

    quotient = ImageMath.lambda_eval(
        lambda args: args["minimum"] / args["minus_one"],
        minimum=minimum,
        minus_one=minus_one,
    )
    remainder = ImageMath.lambda_eval(
        lambda args: args["minimum"] % args["minus_one"],
        minimum=minimum,
        minus_one=minus_one,
    )

    assert quotient.getpixel((0, 0)) == -(2**31)
    assert remainder.getpixel((0, 0)) == 0
    print(f"Pillow {__version__}: CVE-2026-137940 regression PASS")


if __name__ == "__main__":
    main()
