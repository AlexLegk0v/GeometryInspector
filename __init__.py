def classFactory(iface):
    from .plugin import GeomediaInspectorPlugin
    return GeomediaInspectorPlugin(iface)
