import argparse
from contextlib import closing
from functools import partial

from awards.history import read_actuals
from awards.issue import issue_receipt
from awards.photo_desk import (hold_qualifications, initialize_photo_desk_schema,
                               issue_photo_receipt, receive_qualifications)
from awards.receipts import initialize_award_schema, read_receipt
from awards.result_client import ResultClient
from local_http import BusinessError, connect_db, json_server, operation, require_fields


def _issue_operation(result_client):
    def invoke(db, payload):
        if not isinstance(payload, dict):
            raise BusinessError(400, 'expected_object')
        if 'result_id' in payload:
            require_fields(payload, ('request_id', 'result_id', 'place', 'runner'))
            return issue_receipt(db, result_client=result_client, **payload)
        require_fields(payload, ('request_id', 'heat_id', 'place', 'runner'))
        return issue_photo_receipt(db, **payload)

    return invoke


def serve_awards(db_path, port, peer_url):
    result_client = ResultClient(peer_url)
    with closing(connect_db(db_path)) as db, db:
        initialize_award_schema(db)
        initialize_photo_desk_schema(db)
    return json_server(port, db_path, {
        '/issue': _issue_operation(result_client),
        '/receipt': operation(read_receipt, ('request_id',)),
        '/actuals': operation(read_actuals, ('result_id',)),
        '/photo-qualifications': operation(receive_qualifications,
                                           ('heat_id', 'result_id', 'seq', 'places')),
        '/photo-hold': operation(hold_qualifications,
                                 ('heat_id', 'correction_id', 'seq', 'places')),
    })


def main():
    parser = argparse.ArgumentParser(description='Liuan meet awards service')
    parser.add_argument('--db', required=True)
    parser.add_argument('--port', required=True, type=int)
    parser.add_argument('--peer', required=True, help='Timing service URL')
    args = parser.parse_args()
    with serve_awards(args.db, args.port, args.peer) as server:
        print(f'Awards http://127.0.0.1:{server.server_port}', flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass


if __name__ == '__main__':
    main()
