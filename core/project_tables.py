# -*- coding: utf-8 -*-
"""
Mile markers and landmarks live in the same database as the centerline.

Opening a project creates either table when it is not there yet. A centerline
stored in SQL Server gets the tables on that connection. Nothing here asks
for a new GeoPackage.
"""

import os

EXTRA_KEYS = ("mile", "landmark")


def ensure_columns(layer, defs) -> None:
    """Add any of ``defs`` the layer does not already have."""
    from ..compat import make_field
    from .layer_access import ConfigError, ensure_editable

    missing = [d for d in defs
               if layer.fields().lookupField(d.name) < 0 and layer.fields().lookupField(d.physical_name) < 0]
    if not missing:
        return
    ensure_editable(layer)
    layer.beginEditCommand("NENA: add fields")
    try:
        for d in missing:
            if not layer.addAttribute(make_field(d.physical_name, d.ftype, d.length)):
                raise ConfigError(f"Could not add {d.name} to {layer.name()}.")
        layer.endEditCommand()
    except Exception:
        layer.destroyEditCommand()
        raise
    layer.updateFields()


def ensure_extra_layers(pcfg, anchor):
    """
    Open or create the mile-marker and landmark tables next to ``anchor``.

    Returns ``({key: layer}, [titles created])``. A layer already remembered
    by the project is left as it is.
    """
    from qgis.core import QgsProject

    from .layer_access import ConfigError
    from .lookups import container_target
    from .project_config import layer_for, remember, save_project_config
    from .schema_pack import LAYERS_BY_KEY, defs_for, qualified_table
    from .schema_writer import _open_one, create_schema, list_existing

    have = {}
    missing = []
    for key in EXTRA_KEYS:
        layer = layer_for(pcfg.addresses, key)
        if layer is not None:
            ensure_columns(layer, defs_for(key))
            have[key] = layer
        else:
            missing.append(key)
    if not missing:
        return have, []
    if anchor is None:
        return have, []
    target = _same_database(anchor, container_target)
    there = {name.lower() for name in list_existing(target, missing)}
    fresh = []
    opened = []
    for key in missing:
        spec = LAYERS_BY_KEY[key]
        table = qualified_table(spec.table, target.prefix)
        if table.lower() in there:
            layer = _adopt(_open_one(target, table, spec.title))
            ensure_columns(layer, defs_for(key))
            have[key] = layer
            opened.append(key)
        else:
            fresh.append(key)
    if fresh:
        made = create_schema(target, anchor.crs(), fresh)
        for key, layer in made.items():
            have[key] = _adopt(layer)
    project_changed = bool(fresh or opened)
    for key in fresh + opened:
        remember(pcfg.addresses, key, have[key])
    if project_changed:
        save_project_config(pcfg)
    titles = [LAYERS_BY_KEY[key].title for key in fresh]
    return have, titles


def _same_database(anchor, container_target):
    from .layer_access import ConfigError

    try:
        target = container_target(anchor)
    except ConfigError:
        raise
    if target.kind == "gpkg" and not os.path.isfile(target.path):
        raise ConfigError(
            "Mile markers and landmarks go in the same database as the centerline. "
            "This centerline is not in a GeoPackage or a saved database connection.")
    return target


def _adopt(layer):
    """Use the layer already on the map when it is the same table, else add this one."""
    from qgis.core import QgsProject

    source = layer.source()
    for other in QgsProject.instance().mapLayers().values():
        if other is not layer and other.source() == source:
            return other
    if QgsProject.instance().mapLayer(layer.id()) is None:
        QgsProject.instance().addMapLayer(layer)
    return layer
