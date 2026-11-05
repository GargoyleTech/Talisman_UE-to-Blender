"""Package configuration for FINAL FANTASY VII REBIRTH."""

from ...language import strings

from ...core.profiles import GameProfile


PROFILE = GameProfile(
    key="rebirth",
    label=strings.LABEL_FINAL_FANTASY_VII_REBIRTH,
    gargoyle_profile="rebirth",
    engine_label="UE 4.26 (FF7 Rebirth custom profile)",
    package_relative_path=("End", "Content", "Paks"),
    install_root_property="rebirth_install_root",
    usmap_property="rebirth_usmap_path",
)

