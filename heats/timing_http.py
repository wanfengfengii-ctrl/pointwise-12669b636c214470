import argparse
from contextlib import closing
from functools import partial

from closing.actuals_client import ActualsClient
from closing.readback import initialize_closing_schema, read_report
from closing.seal import seal_heat
from finish.events import initialize_finish_schema
from finish.ingest import record_punch
from finish.readout import close_capture, read_provisional
from heats.start import open_heat
from heats.state import initialize_heat_schema
from judging.photo_awards import photo_amend, photo_prepare, photo_publish, photo_status
from judging.photo_client import PhotoDeskClient
from judging.photo_store import initialize_photo_schema
from judging.publication import publish_result
from judging.results import initialize_result_schema, read_result
from local_http import BusinessError, connect_db, json_server, operation


def _open(db, heat_id, runners, start_ms):
    return open_heat(db, heat_id, runners, start_ms).to_wire()


def _provisional(db, heat_id, close=False):
    if type(close) is not bool:
        raise BusinessError(400, 'invalid_boolean', field='close')
    if close:
        return close_capture(db, heat_id)
    return read_provisional(db, heat_id)


def serve_timing(db_path, port, peer_url):
    actuals = ActualsClient(peer_url)
    photo_client = PhotoDeskClient(peer_url)
    with closing(connect_db(db_path)) as db, db:
        initialize_heat_schema(db)
        initialize_finish_schema(db)
        initialize_result_schema(db)
        initialize_closing_schema(db)
        initialize_photo_schema(db)
    return json_server(port, db_path, {
        '/open': operation(_open, ('heat_id', 'runners', 'start_ms')),
        '/punch': operation(record_punch, ('heat_id', 'runner', 'event_id', 'finish_ms')),
        '/provisional': operation(_provisional, ('heat_id',), ('close',)),
        '/publish': operation(publish_result, ('heat_id',), ('rulings',)),
        '/result': operation(read_result, ('result_id',)),
        '/seal': operation(partial(seal_heat, actuals_client=actuals), ('heat_id', 'result_id')),
        '/report': operation(read_report, ('heat_id',)),
        '/photo-publish': operation(photo_publish, ('heat_id', 'photo_id', 'orders')),
        '/photo-status': operation(photo_status, ('heat_id',)),
        '/photo-prepare': operation(partial(photo_prepare, photo_client=photo_client),
                                    ('heat_id', 'result_id')),
        '/photo-amend': operation(partial(photo_amend, photo_client=photo_client),
                                  ('heat_id', 'correction_id', 'expected_result_id',
                                   'photo_id', 'orders')),
    })


def main():
    parser = argparse.ArgumentParser(description='Liuan meet timing service')
    parser.add_argument('--db', required=True)
    parser.add_argument('--port', required=True, type=int)
    parser.add_argument('--peer', required=True, help='Awards service URL')
    args = parser.parse_args()
    with serve_timing(args.db, args.port, args.peer) as server:
        print(f'Timing http://127.0.0.1:{server.server_port}', flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass


if __name__ == '__main__':
    main()
