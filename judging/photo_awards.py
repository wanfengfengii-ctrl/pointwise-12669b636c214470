from finish.events import read_finish_events
from finish.readout import read_closed_groups
from judging.photo_client import HoldRejected, PhotoDeskUnavailable
from judging.photo_orders import current_photo_view, resolve_photo_places, validate_photo_orders
from judging.photo_store import (PhotoAmendment, PhotoPublication, find_photo_amendment,
                                 find_photo_prepare_seq, find_photo_publication,
                                 finalize_photo_amendment, insert_photo_amendment,
                                 insert_photo_prepare, insert_photo_publication, next_photo_seq,
                                 require_photo_publication)
from judging.results import find_result_for_heat
from local_http import BusinessError, identifier


def _status_payload(publication, amendment):
    current_id, view = current_photo_view(publication, amendment)
    return {
        'heat_id': publication.heat_id,
        'result_id': current_id,
        'places': [
            {'place': place, 'runner': runner, 'source_result_id': source, 'photo_id': photo_id}
            for place, runner, source, photo_id in view
        ],
        'amendment': None if amendment is None else {
            'correction_id': amendment.correction_id,
            'state': amendment.state,
        },
    }


def photo_publish(db, heat_id, photo_id, orders):
    identifier(heat_id, 'heat_id')
    photo_id = identifier(photo_id, 'photo_id')
    with db:
        db.execute('BEGIN IMMEDIATE')
        if find_result_for_heat(db, heat_id) is not None:
            raise BusinessError(409, 'result_already_published')
        groups = read_closed_groups(db, heat_id)
        if not groups:
            raise BusinessError(409, 'no_finishers')
        resolved = validate_photo_orders(groups, orders)
        publication = find_photo_publication(db, heat_id)
        if publication is None:
            publication = PhotoPublication(heat_id, f'photo-result-{heat_id}-1', photo_id, resolved)
            insert_photo_publication(db, publication)
        elif (publication.photo_id, publication.orders) != (photo_id, resolved):
            raise BusinessError(409, 'photo_publication_conflict')
        return _status_payload(publication, find_photo_amendment(db, heat_id))


def photo_status(db, heat_id):
    identifier(heat_id, 'heat_id')
    with db:
        db.execute('BEGIN')
        publication = require_photo_publication(db, heat_id)
        return _status_payload(publication, find_photo_amendment(db, heat_id))


def _delivery(db, publication, amendment, seq):
    current_id, view = current_photo_view(publication, amendment)
    events = {event.runner: event for event in read_finish_events(db, publication.heat_id)}
    places = []
    for place, runner, source, photo_id in view:
        if runner is None:
            places.append({'place': place, 'runner': None, 'result_id': None, 'photo_id': None,
                           'event_id': None, 'finish_ms': None, 'elapsed_ms': None})
            continue
        event = events[runner]
        places.append({'place': place, 'runner': runner, 'result_id': source,
                       'photo_id': photo_id, 'event_id': event.event_id,
                       'finish_ms': event.finish_ms, 'elapsed_ms': event.elapsed_ms})
    return {'heat_id': publication.heat_id, 'result_id': current_id, 'seq': seq, 'places': places}


def photo_prepare(db, heat_id, result_id, *, photo_client):
    identifier(heat_id, 'heat_id')
    identifier(result_id, 'result_id')
    with db:
        db.execute('BEGIN IMMEDIATE')
        publication = require_photo_publication(db, heat_id)
        amendment = find_photo_amendment(db, heat_id)
        current_id, _view = current_photo_view(publication, amendment)
        if result_id != current_id:
            raise BusinessError(409, 'result_not_current')
        seq = find_photo_prepare_seq(db, heat_id, result_id)
        if seq is None:
            seq = next_photo_seq(db, heat_id)
            insert_photo_prepare(db, heat_id, result_id, seq)
        delivery = _delivery(db, publication, amendment, seq)
    try:
        photo_client.deliver_qualifications(delivery)
    except PhotoDeskUnavailable as exc:
        raise BusinessError(503, 'prepare_pending') from exc
    return {'heat_id': heat_id, 'result_id': result_id}


def _amendment_payload(publication, amendment):
    result_id = amendment.new_result_id if amendment.state == 'applied' else publication.result_id
    return {'heat_id': amendment.heat_id, 'correction_id': amendment.correction_id,
            'state': amendment.state, 'result_id': result_id}


def photo_amend(db, heat_id, correction_id, expected_result_id, photo_id, orders, *, photo_client):
    identifier(heat_id, 'heat_id')
    identifier(correction_id, 'correction_id')
    identifier(expected_result_id, 'expected_result_id')
    photo_id = identifier(photo_id, 'photo_id')
    with db:
        db.execute('BEGIN IMMEDIATE')
        publication = require_photo_publication(db, heat_id)
        groups = read_closed_groups(db, heat_id)
        resolved = validate_photo_orders(groups, orders)
        amendment = find_photo_amendment(db, heat_id)
        if amendment is not None:
            if amendment.correction_id != correction_id:
                raise BusinessError(409, 'amendment_exists')
            if (amendment.expected_result_id != expected_result_id
                    or amendment.photo_id != photo_id or amendment.orders != resolved):
                raise BusinessError(409, 'correction_conflict')
            if amendment.state != 'pending':
                return _amendment_payload(publication, amendment)
        else:
            current_id, view = current_photo_view(publication, None)
            if expected_result_id != current_id:
                raise BusinessError(409, 'expected_result_mismatch')
            prepared = find_photo_prepare_seq(db, heat_id, publication.result_id) is not None
            amended = resolve_photo_places(resolved)
            affected = tuple(
                place for place, (row, new) in enumerate(zip(view, amended), 1)
                if prepared and row[1] is not None and new != row[1]
            )
            hold_seq = next_photo_seq(db, heat_id) if affected else None
            amendment = PhotoAmendment(heat_id, correction_id, expected_result_id, photo_id,
                                       resolved, 'pending', None, hold_seq, affected)
            insert_photo_amendment(db, amendment)
    if amendment.affected:
        try:
            photo_client.hold_qualifications(heat_id, correction_id,
                                             amendment.hold_seq, amendment.affected)
            outcome = 'applied'
        except HoldRejected:
            outcome = 'rejected'
        except PhotoDeskUnavailable as exc:
            raise BusinessError(503, 'amendment_pending') from exc
    else:
        outcome = 'applied'
    with db:
        db.execute('BEGIN IMMEDIATE')
        amendment = find_photo_amendment(db, heat_id)
        if amendment.state == 'pending':
            new_result_id = f'photo-result-{heat_id}-2' if outcome == 'applied' else None
            finalize_photo_amendment(db, heat_id, outcome, new_result_id)
            amendment = find_photo_amendment(db, heat_id)
        return _amendment_payload(publication, amendment)
