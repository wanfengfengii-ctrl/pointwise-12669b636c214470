import json
from dataclasses import dataclass

from awards.receipts import AwardReceipt, find_receipt, insert_receipt
from local_http import BusinessError, identifier, integer, require_fields


@dataclass(frozen=True)
class Qualification:
    heat_id: str
    place: int
    runner: str | None
    result_id: str | None
    photo_id: str | None
    event_id: str | None
    finish_ms: int | None
    elapsed_ms: int | None
    stopped: bool


def initialize_photo_desk_schema(db):
    db.executescript('''
        CREATE TABLE IF NOT EXISTS photo_qualifications (
            heat_id TEXT NOT NULL,
            place INTEGER NOT NULL,
            runner TEXT,
            result_id TEXT,
            photo_id TEXT,
            event_id TEXT,
            finish_ms INTEGER,
            elapsed_ms INTEGER,
            stopped INTEGER NOT NULL DEFAULT 0,
            PRIMARY KEY (heat_id, place)
        );
        CREATE TABLE IF NOT EXISTS photo_desk_states (
            heat_id TEXT PRIMARY KEY NOT NULL,
            last_seq INTEGER NOT NULL
        );
        CREATE TABLE IF NOT EXISTS photo_holds (
            heat_id TEXT NOT NULL,
            correction_id TEXT NOT NULL,
            places_json TEXT NOT NULL,
            seq INTEGER NOT NULL,
            PRIMARY KEY (heat_id, correction_id)
        );
        CREATE TABLE IF NOT EXISTS photo_place_issues (
            heat_id TEXT NOT NULL,
            place INTEGER NOT NULL,
            request_id TEXT NOT NULL,
            PRIMARY KEY (heat_id, place)
        );
    ''')


def _decode_qualification(row):
    return None if row is None else Qualification(
        row['heat_id'], row['place'], row['runner'], row['result_id'], row['photo_id'],
        row['event_id'], row['finish_ms'], row['elapsed_ms'], bool(row['stopped']))


def find_qualification(db, heat_id, place):
    row = db.execute('SELECT * FROM photo_qualifications WHERE heat_id = ? AND place = ?',
                     (heat_id, place)).fetchone()
    return _decode_qualification(row)


def heat_has_qualifications(db, heat_id):
    return db.execute('SELECT 1 FROM photo_qualifications WHERE heat_id = ? LIMIT 1',
                      (heat_id,)).fetchone() is not None


def _upsert_qualification(db, entry):
    db.execute('''
        INSERT OR REPLACE INTO photo_qualifications
            (heat_id, place, runner, result_id, photo_id, event_id, finish_ms, elapsed_ms, stopped)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, 0)
    ''', (entry.heat_id, entry.place, entry.runner, entry.result_id, entry.photo_id,
          entry.event_id, entry.finish_ms, entry.elapsed_ms))


def _find_desk_seq(db, heat_id):
    row = db.execute('SELECT last_seq FROM photo_desk_states WHERE heat_id = ?', (heat_id,)).fetchone()
    return None if row is None else row['last_seq']


def _set_desk_seq(db, heat_id, seq):
    db.execute('''
        INSERT INTO photo_desk_states (heat_id, last_seq) VALUES (?, ?)
        ON CONFLICT (heat_id) DO UPDATE SET last_seq = excluded.last_seq
    ''', (heat_id, seq))


def _find_hold(db, heat_id, correction_id):
    row = db.execute('SELECT places_json FROM photo_holds WHERE heat_id = ? AND correction_id = ?',
                     (heat_id, correction_id)).fetchone()
    return None if row is None else tuple(json.loads(row['places_json']))


def _insert_hold(db, heat_id, correction_id, places, seq):
    db.execute('INSERT INTO photo_holds (heat_id, correction_id, places_json, seq) VALUES (?, ?, ?, ?)',
               (heat_id, correction_id, json.dumps(list(places)), seq))


def _stop_qualifications(db, heat_id, places):
    db.execute(f'UPDATE photo_qualifications SET stopped = 1 WHERE heat_id = ? AND place IN '
               f'({", ".join("?" for _ in places)})', (heat_id, *places))


def find_photo_issue(db, heat_id, place):
    row = db.execute('SELECT request_id FROM photo_place_issues WHERE heat_id = ? AND place = ?',
                     (heat_id, place)).fetchone()
    return None if row is None else row['request_id']


def _insert_photo_issue(db, heat_id, place, request_id):
    db.execute('INSERT INTO photo_place_issues (heat_id, place, request_id) VALUES (?, ?, ?)',
               (heat_id, place, request_id))


def _validate_delivery_place(raw, position):
    require_fields(raw, ('place', 'runner', 'result_id', 'photo_id', 'event_id',
                         'finish_ms', 'elapsed_ms'))
    if integer(raw['place'], 'place', minimum=1) != position:
        raise BusinessError(400, 'invalid_places')
    if raw['runner'] is None:
        if any(raw[field] is not None
               for field in ('result_id', 'photo_id', 'event_id', 'finish_ms', 'elapsed_ms')):
            raise BusinessError(400, 'invalid_places')
        return (position, None, None, None, None, None, None)
    return (position, identifier(raw['runner'], 'runner'), identifier(raw['result_id'], 'result_id'),
            identifier(raw['photo_id'], 'photo_id'), identifier(raw['event_id'], 'event_id'),
            integer(raw['finish_ms'], 'finish_ms'), integer(raw['elapsed_ms'], 'elapsed_ms', minimum=0))


def receive_qualifications(db, heat_id, result_id, seq, places):
    identifier(heat_id, 'heat_id')
    identifier(result_id, 'result_id')
    integer(seq, 'seq', minimum=1)
    if not isinstance(places, list) or not places:
        raise BusinessError(400, 'invalid_places')
    entries = [_validate_delivery_place(raw, position) for position, raw in enumerate(places, 1)]
    with db:
        db.execute('BEGIN IMMEDIATE')
        last_seq = _find_desk_seq(db, heat_id)
        if last_seq is None or seq >= last_seq:
            for place, runner, source, photo_id, event_id, finish_ms, elapsed_ms in entries:
                _upsert_qualification(db, Qualification(
                    heat_id, place, runner, source, photo_id, event_id, finish_ms, elapsed_ms, False))
            _set_desk_seq(db, heat_id, seq)
        return {'heat_id': heat_id, 'result_id': result_id}


def hold_qualifications(db, heat_id, correction_id, seq, places):
    identifier(heat_id, 'heat_id')
    identifier(correction_id, 'correction_id')
    integer(seq, 'seq', minimum=1)
    if not isinstance(places, list) or not places:
        raise BusinessError(400, 'invalid_places')
    places = tuple(integer(place, 'place', minimum=1) for place in places)
    with db:
        db.execute('BEGIN IMMEDIATE')
        existing = _find_hold(db, heat_id, correction_id)
        if existing is not None:
            if existing != places:
                raise BusinessError(409, 'hold_conflict')
            return {'heat_id': heat_id, 'correction_id': correction_id}
        for place in places:
            if find_photo_issue(db, heat_id, place) is not None:
                raise BusinessError(409, 'place_already_issued', place=place)
        _insert_hold(db, heat_id, correction_id, places, seq)
        _stop_qualifications(db, heat_id, places)
        last_seq = _find_desk_seq(db, heat_id)
        if last_seq is None or seq > last_seq:
            _set_desk_seq(db, heat_id, seq)
        return {'heat_id': heat_id, 'correction_id': correction_id}


def issue_photo_receipt(db, heat_id, request_id, place, runner):
    identifier(heat_id, 'heat_id')
    identifier(request_id, 'request_id')
    identifier(runner, 'runner')
    integer(place, 'place', minimum=1)
    with db:
        db.execute('BEGIN IMMEDIATE')
        saved = find_receipt(db, request_id)
        if saved is not None:
            if (saved.heat_id, saved.place, saved.runner) != (heat_id, place, runner):
                raise BusinessError(409, 'request_conflict')
            return saved
        if not heat_has_qualifications(db, heat_id):
            raise BusinessError(404, 'heat_not_found')
        qualification = find_qualification(db, heat_id, place)
        if qualification is None:
            raise BusinessError(409, 'place_not_in_result')
        if qualification.stopped:
            raise BusinessError(503, 'qualification_pending')
        if qualification.runner is None:
            raise BusinessError(409, 'place_pending')
        if qualification.runner != runner:
            raise BusinessError(409, 'runner_not_at_place')
        if find_photo_issue(db, heat_id, place) is not None:
            raise BusinessError(409, 'place_already_issued')
        receipt = AwardReceipt(receipt_id=f'receipt-{request_id}', request_id=request_id,
                               result_id=qualification.result_id, heat_id=heat_id, place=place,
                               runner=runner, event_id=qualification.event_id,
                               finish_ms=qualification.finish_ms,
                               elapsed_ms=qualification.elapsed_ms,
                               photo_id=qualification.photo_id)
        insert_receipt(db, receipt)
        _insert_photo_issue(db, heat_id, place, request_id)
        return receipt
