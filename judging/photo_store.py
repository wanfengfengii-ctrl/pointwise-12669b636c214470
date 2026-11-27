import json
from dataclasses import dataclass

from heats.state import find_heat
from local_http import BusinessError


@dataclass(frozen=True)
class PhotoPublication:
    heat_id: str
    result_id: str
    photo_id: str
    orders: tuple[tuple[str, ...], ...]


@dataclass(frozen=True)
class PhotoAmendment:
    heat_id: str
    correction_id: str
    expected_result_id: str
    photo_id: str
    orders: tuple[tuple[str, ...], ...]
    state: str
    new_result_id: str | None
    hold_seq: int | None
    affected: tuple[int, ...]


def initialize_photo_schema(db):
    db.executescript('''
        CREATE TABLE IF NOT EXISTS photo_publications (
            heat_id TEXT PRIMARY KEY NOT NULL REFERENCES heats(heat_id),
            result_id TEXT NOT NULL,
            photo_id TEXT NOT NULL,
            orders_json TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS photo_amendments (
            heat_id TEXT PRIMARY KEY NOT NULL REFERENCES heats(heat_id),
            correction_id TEXT NOT NULL,
            expected_result_id TEXT NOT NULL,
            photo_id TEXT NOT NULL,
            orders_json TEXT NOT NULL,
            state TEXT NOT NULL,
            new_result_id TEXT,
            hold_seq INTEGER,
            affected_json TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS photo_prepares (
            heat_id TEXT NOT NULL,
            result_id TEXT NOT NULL,
            seq INTEGER NOT NULL,
            PRIMARY KEY (heat_id, result_id)
        );
        CREATE TABLE IF NOT EXISTS photo_sequences (
            heat_id TEXT PRIMARY KEY NOT NULL,
            next_seq INTEGER NOT NULL
        );
    ''')


def _decode_orders(raw):
    return tuple(tuple(order) for order in json.loads(raw))


def _encode_orders(orders):
    return json.dumps([list(order) for order in orders])


def find_photo_publication(db, heat_id):
    row = db.execute('SELECT * FROM photo_publications WHERE heat_id = ?', (heat_id,)).fetchone()
    if row is None:
        return None
    return PhotoPublication(row['heat_id'], row['result_id'], row['photo_id'],
                            _decode_orders(row['orders_json']))


def require_photo_publication(db, heat_id):
    publication = find_photo_publication(db, heat_id)
    if publication is not None:
        return publication
    if find_heat(db, heat_id) is None:
        raise BusinessError(404, 'heat_not_found')
    raise BusinessError(404, 'photo_result_not_found')


def insert_photo_publication(db, publication):
    db.execute('''
        INSERT INTO photo_publications (heat_id, result_id, photo_id, orders_json)
        VALUES (?, ?, ?, ?)
    ''', (publication.heat_id, publication.result_id, publication.photo_id,
          _encode_orders(publication.orders)))


def find_photo_amendment(db, heat_id):
    row = db.execute('SELECT * FROM photo_amendments WHERE heat_id = ?', (heat_id,)).fetchone()
    if row is None:
        return None
    return PhotoAmendment(row['heat_id'], row['correction_id'], row['expected_result_id'],
                          row['photo_id'], _decode_orders(row['orders_json']), row['state'],
                          row['new_result_id'], row['hold_seq'], tuple(json.loads(row['affected_json'])))


def insert_photo_amendment(db, amendment):
    db.execute('''
        INSERT INTO photo_amendments (heat_id, correction_id, expected_result_id, photo_id,
                                      orders_json, state, new_result_id, hold_seq, affected_json)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
    ''', (amendment.heat_id, amendment.correction_id, amendment.expected_result_id,
          amendment.photo_id, _encode_orders(amendment.orders), amendment.state,
          amendment.new_result_id, amendment.hold_seq, json.dumps(list(amendment.affected))))


def finalize_photo_amendment(db, heat_id, state, new_result_id):
    db.execute('UPDATE photo_amendments SET state = ?, new_result_id = ? WHERE heat_id = ?',
               (state, new_result_id, heat_id))


def find_photo_prepare_seq(db, heat_id, result_id):
    row = db.execute('SELECT seq FROM photo_prepares WHERE heat_id = ? AND result_id = ?',
                     (heat_id, result_id)).fetchone()
    return None if row is None else row['seq']


def insert_photo_prepare(db, heat_id, result_id, seq):
    db.execute('INSERT INTO photo_prepares (heat_id, result_id, seq) VALUES (?, ?, ?)',
               (heat_id, result_id, seq))


def next_photo_seq(db, heat_id):
    row = db.execute('SELECT next_seq FROM photo_sequences WHERE heat_id = ?', (heat_id,)).fetchone()
    if row is None:
        db.execute('INSERT INTO photo_sequences (heat_id, next_seq) VALUES (?, 2)', (heat_id,))
        return 1
    seq = row['next_seq']
    db.execute('UPDATE photo_sequences SET next_seq = ? WHERE heat_id = ?', (seq + 1, heat_id))
    return seq
