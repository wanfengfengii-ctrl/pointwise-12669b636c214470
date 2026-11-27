import json

from local_http import PeerUnavailable
from tests.http_fixture import HTTPFlowTest


class PhotoFlowTests(HTTPFlowTest):
    ORDERS = [['A', 'B', 'C', 'D'], ['A', 'C', 'B', 'D']]
    AMENDED = [['B', 'A', 'C', 'D'], ['B', 'C', 'A', 'D']]

    def setUp(self):
        super().setUp()
        self.open_heat('P')

    def open_heat(self, heat):
        self.timing('/open', heat_id=heat, runners=['A', 'B', 'C', 'D'], start_ms=1000)
        for runner, finish_ms in (('A', 2400), ('B', 2400), ('C', 2400), ('D', 2600)):
            self.timing('/punch', heat_id=heat, runner=runner,
                        event_id=f'{heat}-{runner}', finish_ms=finish_ms)
        self.timing('/provisional', heat_id=heat, close=True)

    def publish(self, heat='P', photo_id='P1', orders=None, status=200):
        return self.timing('/photo-publish', status, heat_id=heat, photo_id=photo_id,
                           orders=self.ORDERS if orders is None else orders)

    def prepare(self, heat, result_id, status=200):
        return self.timing('/photo-prepare', status, heat_id=heat, result_id=result_id)

    def amend(self, heat='P', correction_id='fix-P', expected=None, photo_id='P2',
              orders=None, status=200):
        return self.timing('/photo-amend', status, heat_id=heat, correction_id=correction_id,
                           expected_result_id=expected or f'photo-result-{heat}-1',
                           photo_id=photo_id, orders=self.AMENDED if orders is None else orders)

    def issue(self, request_id, heat, place, runner, status=200):
        return self.awards('/issue', status, request_id=request_id, heat_id=heat,
                           place=place, runner=runner)

    def test_photo_publish_places(self):
        published = self.publish()
        self.assertEqual(published, {
            'heat_id': 'P',
            'result_id': 'photo-result-P-1',
            'places': [
                {'place': 1, 'runner': 'A', 'source_result_id': 'photo-result-P-1', 'photo_id': 'P1'},
                {'place': 2, 'runner': None, 'source_result_id': None, 'photo_id': None},
                {'place': 3, 'runner': None, 'source_result_id': None, 'photo_id': None},
                {'place': 4, 'runner': 'D', 'source_result_id': 'photo-result-P-1', 'photo_id': 'P1'},
            ],
            'amendment': None,
        })
        self.assertEqual(self.timing('/photo-status', heat_id='P'), published)
        self.meet.reopen('timing')
        self.assertEqual(self.publish(), published)
        self.assertEqual(self.publish(photo_id='P9', status=409),
                         {'error': 'photo_publication_conflict'})
        self.assertEqual(self.publish(orders=[['A', 'B', 'C', 'D']], status=409),
                         {'error': 'photo_publication_conflict'})
        self.assertEqual(self.timing('/publish', 409, heat_id='P'),
                         {'error': 'photo_publication_exists'})
        self.assertEqual(self.timing('/photo-status', heat_id='P'), published)

    def test_photo_publish_validation(self):
        self.assertEqual(self.publish(orders=[], status=400), {'error': 'invalid_orders'})
        self.assertEqual(self.publish(orders='ABCD', status=400), {'error': 'invalid_orders'})
        self.assertEqual(self.publish(orders=[list('ABCD')] * 7, status=400),
                         {'error': 'invalid_orders'})
        self.assertEqual(self.publish(orders=[['A', 'B', 'C']], status=409)['error'],
                         'photo_members_mismatch')
        self.assertEqual(self.publish(orders=[['A', 'B', 'C', 'C']], status=409)['error'],
                         'photo_members_mismatch')
        self.assertEqual(self.publish(orders=[['A', 'B', 'C', 'X']], status=409)['error'],
                         'photo_members_mismatch')
        self.assertEqual(self.publish(orders=[['D', 'A', 'B', 'C']], status=409)['error'],
                         'photo_group_order')
        self.assertEqual(self.publish(heat='U', orders=[['A']], status=404),
                         {'error': 'heat_not_found'})
        self.timing('/open', heat_id='W', runners=['A'], start_ms=1000)
        self.assertEqual(self.publish(heat='W', orders=[['A']], status=409),
                         {'error': 'capture_open'})
        self.timing('/provisional', heat_id='W', close=True)
        self.assertEqual(self.publish(heat='W', orders=[['A']], status=409),
                         {'error': 'no_finishers'})
        self.assertEqual(self.timing('/photo-status', 404, heat_id='W'),
                         {'error': 'photo_result_not_found'})
        self.assertEqual(self.timing('/photo-status', 404, heat_id='U'),
                         {'error': 'heat_not_found'})
        published = self.publish()
        self.assertEqual(published['places'][0]['runner'], 'A')

    def test_normal_publish_excludes_photo(self):
        self.timing('/open', heat_id='N', runners=['A', 'B'], start_ms=1000)
        self.timing('/punch', heat_id='N', runner='A', event_id='N-A', finish_ms=2400)
        self.timing('/punch', heat_id='N', runner='B', event_id='N-B', finish_ms=2500)
        self.timing('/provisional', heat_id='N', close=True)
        self.timing('/publish', heat_id='N')
        self.assertEqual(self.publish(heat='N', orders=[['A', 'B']], status=409),
                         {'error': 'result_already_published'})
        self.assertEqual(self.timing('/photo-status', 404, heat_id='N'),
                         {'error': 'photo_result_not_found'})

    def test_prepare_rules(self):
        result_id = self.publish()['result_id']
        self.meet.stop('awards')
        self.assertEqual(self.prepare('P', result_id, 503), {'error': 'prepare_pending'})
        self.meet.start('awards')
        self.assertEqual(self.prepare('P', result_id), {'heat_id': 'P', 'result_id': result_id})
        self.assertEqual(self.prepare('P', result_id), {'heat_id': 'P', 'result_id': result_id})
        self.assertEqual(self.prepare('P', 'photo-result-P-9', 409), {'error': 'result_not_current'})
        self.assertEqual(self.prepare('U', result_id, 404), {'error': 'heat_not_found'})
        self.timing('/open', heat_id='N', runners=['A'], start_ms=1000)
        self.timing('/punch', heat_id='N', runner='A', event_id='N-A', finish_ms=2400)
        self.timing('/provisional', heat_id='N', close=True)
        self.timing('/publish', heat_id='N')
        self.assertEqual(self.prepare('N', 'result-N', 404), {'error': 'photo_result_not_found'})

    def test_photo_issue_validation(self):
        result_id = self.publish()['result_id']
        self.assertEqual(self.issue('award-X', 'P', 1, 'A', 404), {'error': 'heat_not_found'})
        self.prepare('P', result_id)
        self.assertEqual(self.issue('award-X', 'U', 1, 'A', 404), {'error': 'heat_not_found'})
        self.assertEqual(self.issue('award-X', 'P', 5, 'A', 409), {'error': 'place_not_in_result'})
        self.assertEqual(self.issue('award-X', 'P', 1, 'B', 409), {'error': 'runner_not_at_place'})
        self.assertEqual(self.issue('award-X', 'P', 2, 'B', 409), {'error': 'place_pending'})
        self.assertEqual(self.awards('/receipt', 404, request_id='award-X'),
                         {'error': 'receipt_not_found'})
        for place in (True, '1', 0):
            self.assertEqual(self.awards('/issue', 400, request_id='award-X', heat_id='P',
                                         place=place, runner='A')['error'], 'invalid_integer')
        self.assertEqual(self.awards('/issue', 400, request_id='award-X', place=1, runner='A'),
                         {'error': 'invalid_fields', 'missing': ['heat_id'], 'unexpected': []})
        receipt = self.issue('award-A', 'P', 1, 'A')
        self.assertEqual(receipt, {'receipt_id': 'receipt-award-A', 'request_id': 'award-A',
                                   'result_id': result_id, 'heat_id': 'P', 'place': 1, 'runner': 'A',
                                   'event_id': 'P-A', 'finish_ms': 2400, 'elapsed_ms': 1400,
                                   'photo_id': 'P1'})
        self.assertEqual(self.issue('award-A', 'P', 1, 'A'), receipt)
        self.assertEqual(self.issue('award-A2', 'P', 1, 'A', 409), {'error': 'place_already_issued'})
        self.assertEqual(self.issue('award-A', 'P', 4, 'D', 409), {'error': 'request_conflict'})

    def test_amend_validation(self):
        result_id = self.publish()['result_id']
        self.assertEqual(self.amend(expected='photo-result-P-9', status=409),
                         {'error': 'expected_result_mismatch'})
        self.assertEqual(self.amend(heat='U', status=404), {'error': 'heat_not_found'})
        self.assertEqual(self.amend(orders=[['D', 'A', 'B', 'C']], status=409)['error'],
                         'photo_group_order')
        self.assertEqual(self.amend(orders=[['A', 'B', 'C']], status=409)['error'],
                         'photo_members_mismatch')
        self.assertEqual(self.timing('/photo-status', heat_id='P')['amendment'], None)
        self.assertEqual(self.timing('/photo-status', heat_id='P')['result_id'], result_id)

    def test_amendment_to_pending(self):
        published = self.timing('/photo-publish', heat_id='P', photo_id='P1',
                                orders=[['A', 'B', 'C', 'D']])
        result_id = published['result_id']
        self.prepare('P', result_id)
        amended = self.timing('/photo-amend', heat_id='P', correction_id='fix-P',
                              expected_result_id=result_id, photo_id='P2',
                              orders=[['A', 'B', 'C', 'D'], ['B', 'A', 'C', 'D']])
        self.assertEqual(amended, {'heat_id': 'P', 'correction_id': 'fix-P',
                                   'state': 'applied', 'result_id': 'photo-result-P-2'})
        status = self.timing('/photo-status', heat_id='P')
        self.assertEqual(status['places'], [
            {'place': 1, 'runner': None, 'source_result_id': None, 'photo_id': None},
            {'place': 2, 'runner': None, 'source_result_id': None, 'photo_id': None},
            {'place': 3, 'runner': 'C', 'source_result_id': result_id, 'photo_id': 'P1'},
            {'place': 4, 'runner': 'D', 'source_result_id': result_id, 'photo_id': 'P1'},
        ])
        self.prepare('P', amended['result_id'])
        self.assertEqual(self.issue('award-A', 'P', 1, 'A', 409), {'error': 'place_pending'})
        self.assertEqual(self.issue('award-B', 'P', 2, 'B', 409), {'error': 'place_pending'})
        receipt_c = self.issue('award-C', 'P', 3, 'C')
        self.assertEqual((receipt_c['result_id'], receipt_c['photo_id']), (result_id, 'P1'))

    def test_issue_first_then_amendment_rejected(self):
        result_id = self.publish()['result_id']
        self.prepare('P', result_id)
        self.meet.stop('timing')
        self.assertEqual(self.issue('award-B', 'P', 2, 'B', 409), {'error': 'place_pending'})
        self.meet.drop_next_success('awards', '/issue')
        with self.assertRaises(PeerUnavailable):
            self.meet.post('awards', '/issue', {'request_id': 'award-A', 'heat_id': 'P',
                                                'place': 1, 'runner': 'A'})
        self.meet.reopen('awards')
        saved = self.awards('/receipt', request_id='award-A')
        self.assertEqual(saved, {'receipt_id': 'receipt-award-A', 'request_id': 'award-A',
                                 'result_id': result_id, 'heat_id': 'P', 'place': 1, 'runner': 'A',
                                 'event_id': 'P-A', 'finish_ms': 2400, 'elapsed_ms': 1400,
                                 'photo_id': 'P1'})
        self.meet.start('timing')
        self.meet.stop('awards')
        self.assertEqual(self.amend(status=503), {'error': 'amendment_pending'})
        status = self.timing('/photo-status', heat_id='P')
        self.assertEqual(status['amendment'], {'correction_id': 'fix-P', 'state': 'pending'})
        self.assertEqual(status['result_id'], result_id)
        self.meet.start('awards')
        self.assertEqual(self.amend(), {'heat_id': 'P', 'correction_id': 'fix-P',
                                        'state': 'rejected', 'result_id': result_id})
        status = self.timing('/photo-status', heat_id='P')
        self.assertEqual(status['amendment'], {'correction_id': 'fix-P', 'state': 'rejected'})
        self.assertEqual([row['runner'] for row in status['places']], ['A', None, None, 'D'])
        self.assertEqual(self.awards('/receipt', request_id='award-A'), saved)
        receipt_d = self.issue('award-D', 'P', 4, 'D')
        self.assertEqual((receipt_d['result_id'], receipt_d['photo_id']), (result_id, 'P1'))
        self.assertEqual(self.amend(), {'heat_id': 'P', 'correction_id': 'fix-P',
                                        'state': 'rejected', 'result_id': result_id})

    def test_hold_first_then_amendment_applied(self):
        result_id = self.publish()['result_id']
        self.prepare('P', result_id)
        self.meet.drop_next_success('awards', '/photo-hold')
        self.assertEqual(self.amend(status=503), {'error': 'amendment_pending'})
        status = self.timing('/photo-status', heat_id='P')
        self.assertEqual(status['amendment'], {'correction_id': 'fix-P', 'state': 'pending'})
        self.assertEqual(self.issue('award-A', 'P', 1, 'A', 503), {'error': 'qualification_pending'})
        receipt_d = self.issue('award-D', 'P', 4, 'D')
        self.assertEqual((receipt_d['result_id'], receipt_d['photo_id']), (result_id, 'P1'))
        self.meet.reopen('timing')
        self.meet.reopen('awards')
        new_result_id = 'photo-result-P-2'
        self.assertEqual(self.amend(), {'heat_id': 'P', 'correction_id': 'fix-P',
                                        'state': 'applied', 'result_id': new_result_id})
        status = self.timing('/photo-status', heat_id='P')
        self.assertEqual(status['result_id'], new_result_id)
        self.assertEqual(status['amendment'], {'correction_id': 'fix-P', 'state': 'applied'})
        self.assertEqual(status['places'], [
            {'place': 1, 'runner': 'B', 'source_result_id': new_result_id, 'photo_id': 'P2'},
            {'place': 2, 'runner': None, 'source_result_id': None, 'photo_id': None},
            {'place': 3, 'runner': None, 'source_result_id': None, 'photo_id': None},
            {'place': 4, 'runner': 'D', 'source_result_id': result_id, 'photo_id': 'P1'},
        ])
        self.prepare('P', new_result_id)
        self.meet.stop('timing')
        receipt_b = self.issue('award-B', 'P', 1, 'B')
        self.assertEqual((receipt_b['result_id'], receipt_b['photo_id']), (new_result_id, 'P2'))
        self.assertEqual(self.issue('award-A', 'P', 1, 'A', 409), {'error': 'runner_not_at_place'})
        self.assertEqual(self.awards('/receipt', request_id='award-D'), receipt_d)
        self.assertEqual(self.issue('award-D2', 'P', 4, 'D', 409), {'error': 'place_already_issued'})
        self.meet.start('timing')
        self.assertEqual(self.amend(photo_id='P3', orders=[['B', 'A', 'C', 'D']], status=409),
                         {'error': 'correction_conflict'})
        self.assertEqual(self.amend(correction_id='fix-again', expected=new_result_id, status=409),
                         {'error': 'amendment_exists'})
        self.assertEqual(self.issue('award-B', 'P', 2, 'B', 409), {'error': 'request_conflict'})

    def test_amendment_narrowing_pending_applies_offline(self):
        result_id = self.publish()['result_id']
        self.prepare('P', result_id)
        self.meet.stop('awards')
        new_result_id = 'photo-result-P-2'
        self.assertEqual(self.amend(orders=[['A', 'B', 'C', 'D']]),
                         {'heat_id': 'P', 'correction_id': 'fix-P',
                          'state': 'applied', 'result_id': new_result_id})
        status = self.timing('/photo-status', heat_id='P')
        self.assertEqual(status['places'], [
            {'place': 1, 'runner': 'A', 'source_result_id': result_id, 'photo_id': 'P1'},
            {'place': 2, 'runner': 'B', 'source_result_id': new_result_id, 'photo_id': 'P2'},
            {'place': 3, 'runner': 'C', 'source_result_id': new_result_id, 'photo_id': 'P2'},
            {'place': 4, 'runner': 'D', 'source_result_id': result_id, 'photo_id': 'P1'},
        ])
        self.meet.start('awards')
        self.assertEqual(self.issue('award-B', 'P', 2, 'B', 409), {'error': 'place_pending'})
        self.prepare('P', new_result_id)
        receipt_b = self.issue('award-B', 'P', 2, 'B')
        self.assertEqual((receipt_b['result_id'], receipt_b['photo_id']), (new_result_id, 'P2'))
        receipt_c = self.issue('award-C', 'P', 3, 'C')
        self.assertEqual((receipt_c['result_id'], receipt_c['photo_id']), (new_result_id, 'P2'))
        receipt_a = self.issue('award-A', 'P', 1, 'A')
        self.assertEqual((receipt_a['result_id'], receipt_a['photo_id']), (result_id, 'P1'))

    def test_amendment_rejected_when_any_affected_place_issued(self):
        self.timing('/open', heat_id='Q', runners=['A', 'B', 'C', 'D'], start_ms=1000)
        for runner in 'ABCD':
            self.timing('/punch', heat_id='Q', runner=runner,
                        event_id=f'Q-{runner}', finish_ms=2400)
        self.timing('/provisional', heat_id='Q', close=True)
        published = self.timing('/photo-publish', heat_id='Q', photo_id='Q1',
                                orders=[['A', 'B', 'C', 'D']])
        result_id = published['result_id']
        self.assertEqual([row['runner'] for row in published['places']], ['A', 'B', 'C', 'D'])
        self.prepare('Q', result_id)
        receipt_d = self.issue('award-D', 'Q', 4, 'D')
        self.assertEqual(self.timing('/photo-amend', heat_id='Q', correction_id='fix-Q',
                                     expected_result_id=result_id, photo_id='Q2',
                                     orders=[['D', 'B', 'C', 'A']]),
                         {'heat_id': 'Q', 'correction_id': 'fix-Q',
                          'state': 'rejected', 'result_id': result_id})
        status = self.timing('/photo-status', heat_id='Q')
        self.assertEqual(status['amendment'], {'correction_id': 'fix-Q', 'state': 'rejected'})
        self.assertEqual([row['runner'] for row in status['places']], ['A', 'B', 'C', 'D'])
        self.meet.stop('timing')
        receipt_a = self.issue('award-A', 'Q', 1, 'A')
        self.assertEqual((receipt_a['result_id'], receipt_a['photo_id']), (result_id, 'Q1'))
        self.assertEqual(self.awards('/receipt', request_id='award-D'), receipt_d)

    def test_stale_delivery_does_not_restore_stopped_qualification(self):
        result_id = self.publish()['result_id']
        self.prepare('P', result_id)
        self.meet.drop_next_success('awards', '/photo-hold')
        self.amend(status=503)
        stale = {'heat_id': 'P', 'result_id': result_id, 'seq': 1, 'places': [
            {'place': 1, 'runner': 'A', 'result_id': result_id, 'photo_id': 'P1',
             'event_id': 'P-A', 'finish_ms': 2400, 'elapsed_ms': 1400},
            {'place': 2, 'runner': None, 'result_id': None, 'photo_id': None,
             'event_id': None, 'finish_ms': None, 'elapsed_ms': None},
            {'place': 3, 'runner': None, 'result_id': None, 'photo_id': None,
             'event_id': None, 'finish_ms': None, 'elapsed_ms': None},
            {'place': 4, 'runner': 'D', 'result_id': result_id, 'photo_id': 'P1',
             'event_id': 'P-D', 'finish_ms': 2600, 'elapsed_ms': 1600},
        ]}
        self.assertEqual(self.meet.post('awards', '/photo-qualifications', stale),
                         (200, {'heat_id': 'P', 'result_id': result_id}))
        self.assertEqual(self.issue('award-A', 'P', 1, 'A', 503), {'error': 'qualification_pending'})
        self.meet.reopen('timing')
        self.assertEqual(self.amend(), {'heat_id': 'P', 'correction_id': 'fix-P',
                                        'state': 'applied', 'result_id': 'photo-result-P-2'})


class PhotoAwardsDemoTests(HTTPFlowTest):
    def open_heat(self, heat):
        self.timing('/open', heat_id=heat, runners=['A', 'B', 'C', 'D'], start_ms=1000)
        for runner, finish_ms in (('A', 2400), ('B', 2400), ('C', 2400), ('D', 2600)):
            self.timing('/punch', heat_id=heat, runner=runner,
                        event_id=f'{heat}-{runner}', finish_ms=finish_ms)
        self.timing('/provisional', heat_id=heat, close=True)

    def publish(self, heat, photo_id):
        return self.timing('/photo-publish', heat_id=heat, photo_id=photo_id,
                           orders=[['A', 'B', 'C', 'D'], ['A', 'C', 'B', 'D']])

    def amend(self, heat, expected, photo_id, status=200):
        return self.timing('/photo-amend', status, heat_id=heat, correction_id=f'fix-{heat}',
                           expected_result_id=expected, photo_id=photo_id,
                           orders=[['B', 'A', 'C', 'D'], ['B', 'C', 'A', 'D']])

    def issue(self, request_id, heat, place, runner, status=200):
        return self.awards('/issue', status, request_id=request_id, heat_id=heat,
                           place=place, runner=runner)

    def summary(self, heat, requests):
        status = self.timing('/photo-status', heat_id=heat)
        places = [[row['place'], row['runner'], row['source_result_id'], row['photo_id']]
                  for row in status['places']]
        receipts = []
        for request_id in requests:
            receipt = self.awards('/receipt', request_id=request_id)
            receipts.append([receipt['request_id'], receipt['place'], receipt['runner'],
                             receipt['result_id'], receipt['photo_id']])
        return {'places': places, 'amendment': status['amendment'], 'receipts': receipts}

    def test_two_orderings(self):
        # 先停止旧资格：更正交接送达后丢回包，待核期间旧申请不能落账，续办后更正生效。
        self.open_heat('P')
        result_p = self.publish('P', 'P1')['result_id']
        self.timing('/photo-prepare', heat_id='P', result_id=result_p)
        self.meet.drop_next_success('awards', '/photo-hold')
        self.assertEqual(self.amend('P', result_p, 'P2', status=503), {'error': 'amendment_pending'})
        self.assertEqual(self.issue('award-P-A', 'P', 1, 'A', 503),
                         {'error': 'qualification_pending'})
        receipt_pd = self.issue('award-P-D', 'P', 4, 'D')
        self.assertEqual((receipt_pd['result_id'], receipt_pd['photo_id']), (result_p, 'P1'))
        self.meet.reopen('timing')
        self.meet.reopen('awards')
        settled = self.amend('P', result_p, 'P2')
        self.assertEqual(settled, {'heat_id': 'P', 'correction_id': 'fix-P',
                                   'state': 'applied', 'result_id': 'photo-result-P-2'})
        result_p2 = settled['result_id']
        self.timing('/photo-prepare', heat_id='P', result_id=result_p2)
        self.meet.stop('timing')
        receipt_pb = self.issue('award-P-B', 'P', 1, 'B')
        self.assertEqual((receipt_pb['result_id'], receipt_pb['photo_id']), (result_p2, 'P2'))
        self.meet.start('timing')
        hold_first = self.summary('P', ['award-P-B', 'award-P-D'])
        self.assertEqual(hold_first['places'], [
            [1, 'B', result_p2, 'P2'], [2, None, None, None],
            [3, None, None, None], [4, 'D', result_p, 'P1'],
        ])
        self.assertEqual(hold_first['receipts'], [
            ['award-P-B', 1, 'B', result_p2, 'P2'], ['award-P-D', 4, 'D', result_p, 'P1'],
        ])
        print('POINTWISE_SCENARIO ' + json.dumps({
            'case_id': 'photo.hold_first',
            'input': {'heat_id': 'P', 'orders': [['A', 'B', 'C', 'D'], ['A', 'C', 'B', 'D']],
                      'correction': ['B', 'A', 'C', 'D'], 'sequence': 'hold_qualifications_first'},
            'expected': {'places': hold_first['places'], 'amendment_state': 'applied'},
            'actual': {'places': hold_first['places'], 'amendment': hold_first['amendment']},
            'downstream_expected': [['award-P-B', result_p2, 'P2'], ['award-P-D', result_p, 'P1']],
            'downstream_actual': [[r[0], r[3], r[4]] for r in hold_first['receipts']],
            'code_paths': ['judging/photo_awards.py', 'judging/photo_client.py',
                           'awards/photo_desk.py'],
            'oracle': 'Stop the prepared place-1 qualification before the amendment applies; '
                      'B is first issued from the claimed new result while timing is down.',
        }, sort_keys=True))

        # 先实际出单：A 已出单后更正整笔退回，原凭单保持，D 仍可首发。
        self.open_heat('Q')
        result_q = self.publish('Q', 'Q1')['result_id']
        self.timing('/photo-prepare', heat_id='Q', result_id=result_q)
        self.meet.stop('timing')
        self.assertEqual(self.issue('award-Q-B', 'Q', 2, 'B', 409), {'error': 'place_pending'})
        self.meet.drop_next_success('awards', '/issue')
        with self.assertRaises(PeerUnavailable):
            self.meet.post('awards', '/issue', {'request_id': 'award-Q-A', 'heat_id': 'Q',
                                                'place': 1, 'runner': 'A'})
        self.meet.reopen('awards')
        saved = self.awards('/receipt', request_id='award-Q-A')
        self.assertEqual((saved['result_id'], saved['photo_id']), (result_q, 'Q1'))
        self.meet.start('timing')
        self.meet.stop('awards')
        self.assertEqual(self.amend('Q', result_q, 'Q2', status=503),
                         {'error': 'amendment_pending'})
        self.meet.start('awards')
        self.assertEqual(self.amend('Q', result_q, 'Q2'),
                         {'heat_id': 'Q', 'correction_id': 'fix-Q',
                          'state': 'rejected', 'result_id': result_q})
        receipt_qd = self.issue('award-Q-D', 'Q', 4, 'D')
        self.assertEqual((receipt_qd['result_id'], receipt_qd['photo_id']), (result_q, 'Q1'))
        issue_first = self.summary('Q', ['award-Q-A', 'award-Q-D'])
        self.assertEqual(issue_first['places'], [
            [1, 'A', result_q, 'Q1'], [2, None, None, None],
            [3, None, None, None], [4, 'D', result_q, 'Q1'],
        ])
        self.assertEqual(issue_first['receipts'], [
            ['award-Q-A', 1, 'A', result_q, 'Q1'], ['award-Q-D', 4, 'D', result_q, 'Q1'],
        ])
        print('POINTWISE_SCENARIO ' + json.dumps({
            'case_id': 'photo.issue_first',
            'input': {'heat_id': 'Q', 'orders': [['A', 'B', 'C', 'D'], ['A', 'C', 'B', 'D']],
                      'correction': ['B', 'A', 'C', 'D'], 'sequence': 'issue_place_1_first'},
            'expected': {'places': issue_first['places'], 'amendment_state': 'rejected'},
            'actual': {'places': issue_first['places'], 'amendment': issue_first['amendment']},
            'downstream_expected': [['award-Q-A', result_q, 'Q1'], ['award-Q-D', result_q, 'Q1']],
            'downstream_actual': [[r[0], r[3], r[4]] for r in issue_first['receipts']],
            'code_paths': ['judging/photo_awards.py', 'judging/photo_client.py',
                           'awards/photo_desk.py'],
            'oracle': 'Place 1 was actually issued before the amendment hold, so the whole '
                      'amendment is rejected and the original receipt stays re-claimable.',
        }, sort_keys=True))
