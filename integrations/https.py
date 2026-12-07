import ssl


def verified_tls_context() -> ssl.SSLContext:
    from certifi import where

    context = ssl.create_default_context()
    context.load_verify_locations(cafile=where())
    return context
