from museum_storage import BusinessError, identifier


def read_handover(archive, handover_id):
    result = archive.get(identifier(handover_id))
    if result is None:
        raise BusinessError(404, 'handover_not_found')
    return result
