def classFactory(iface):  # pylint: disable=invalid-name
    from .i18n import install_translator, remove_translator

    translator = install_translator()
    try:
        from .plugin import NenaRclPlugin

        plugin = NenaRclPlugin(iface)
    except Exception:
        remove_translator(translator)
        raise
    plugin._translator = translator
    return plugin
