from local_http import PeerUnavailable, local_url, post_json


class PhotoDeskUnavailable(Exception):
    pass


class HoldRejected(Exception):
    pass


class PhotoDeskClient:
    def __init__(self, peer_url):
        self.peer_url = local_url(peer_url)

    def deliver_qualifications(self, delivery):
        try:
            status, _payload = post_json(self.peer_url, '/photo-qualifications', delivery)
        except PeerUnavailable as exc:
            raise PhotoDeskUnavailable('Qualification delivery unavailable') from exc
        if status != 200:
            raise PhotoDeskUnavailable(f'Qualification endpoint returned HTTP {status}')

    def hold_qualifications(self, heat_id, correction_id, seq, places):
        try:
            status, payload = post_json(self.peer_url, '/photo-hold', {
                'heat_id': heat_id,
                'correction_id': correction_id,
                'seq': seq,
                'places': list(places),
            })
        except PeerUnavailable as exc:
            raise PhotoDeskUnavailable('Hold delivery unavailable') from exc
        if status == 409 and isinstance(payload, dict) and payload.get('error') == 'place_already_issued':
            raise HoldRejected()
        if status != 200:
            raise PhotoDeskUnavailable(f'Hold endpoint returned HTTP {status}')
