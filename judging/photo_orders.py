from local_http import BusinessError, identifier


def validate_photo_orders(groups, orders):
    if not isinstance(orders, list) or not 1 <= len(orders) <= 6:
        raise BusinessError(400, 'invalid_orders')
    canonical = []
    for index, group in enumerate(groups):
        for event in group.events:
            canonical.append((event.runner, index))
    group_of = dict(canonical)
    group_sequence = [index for _, index in canonical]
    resolved = []
    for raw in orders:
        if not isinstance(raw, list):
            raise BusinessError(400, 'invalid_orders')
        order = tuple(identifier(runner, 'runner') for runner in raw)
        if len(order) != len(canonical) or set(order) != set(group_of):
            raise BusinessError(409, 'photo_members_mismatch')
        if [group_of[runner] for runner in order] != group_sequence:
            raise BusinessError(409, 'photo_group_order')
        resolved.append(order)
    return tuple(resolved)


def resolve_photo_places(orders):
    places = []
    for index in range(len(orders[0])):
        runners = {order[index] for order in orders}
        places.append(runners.pop() if len(runners) == 1 else None)
    return tuple(places)


def current_photo_view(publication, amendment):
    initial = resolve_photo_places(publication.orders)
    if amendment is None or amendment.state != 'applied':
        return publication.result_id, tuple(
            (place, runner,
             publication.result_id if runner is not None else None,
             publication.photo_id if runner is not None else None)
            for place, runner in enumerate(initial, 1)
        )
    amended = resolve_photo_places(amendment.orders)
    places = []
    for place, (old, new) in enumerate(zip(initial, amended), 1):
        if old is not None and new == old:
            places.append((place, new, publication.result_id, publication.photo_id))
        elif new is not None:
            places.append((place, new, amendment.new_result_id, amendment.photo_id))
        else:
            places.append((place, None, None, None))
    return amendment.new_result_id, tuple(places)
