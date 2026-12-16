import unittest
from datetime import datetime, timezone, timedelta
from pulsewatch.domain import apply, Outcome, State, Event, Status, Policy
from pulsewatch.schedule import due_slot
from pulsewatch.security import issue_key, key_digest, verify_key, target_host, public_addresses

class IncidentTests(unittest.TestCase):
    def test_open_recover_and_dedup(self):
        s = State()
        events = []
        for i, outcome in enumerate([Outcome.FAILURE]*3 + [Outcome.SUCCESS]*3):
            r = apply(s, i, outcome)
            s = r.state
            if r.event: events.append(r.event)
        self.assertEqual(events, [Event.OPEN, Event.CLOSE])
        self.assertEqual(s.status, Status.UP)
    def test_duplicate_and_stale(self):
        s = apply(State(), 5, Outcome.FAILURE).state
        for slot in (4,5):
            r = apply(s, slot, Outcome.FAILURE)
            self.assertFalse(r.accepted)
            self.assertEqual(r.state,s)
    def test_gap_breaks_failure_streak(self):
        s = apply(State(), 0, Outcome.FAILURE).state
        self.assertIsNone(apply(s, 2, Outcome.FAILURE).event)
    def test_unknown_preserves_incident(self):
        s = apply(State(), 0, Outcome.FAILURE, Policy(1,2)).state
        r = apply(s, 1, Outcome.UNKNOWN)
        self.assertTrue(r.state.incident_open)
        self.assertEqual(r.state.status, Status.UNKNOWN)
        self.assertIsNone(r.event)
    def test_flapping_resets_recovery(self):
        s = apply(State(), 0, Outcome.FAILURE, Policy(1,2)).state
        for slot,outcome in [(1,Outcome.SUCCESS),(2,Outcome.FAILURE),(3,Outcome.SUCCESS)]:
            s = apply(s,slot,outcome).state
        self.assertEqual(s.status,Status.RECOVERING)
        self.assertEqual(apply(s,4,Outcome.SUCCESS).event,Event.CLOSE)
    def test_gap_breaks_recovery(self):
        s = apply(State(),0,Outcome.FAILURE,Policy(1,2)).state
        s = apply(s,1,Outcome.SUCCESS).state
        self.assertTrue(apply(s,3,Outcome.SUCCESS).state.incident_open)
    def test_policy_validation(self):
        with self.assertRaises(ValueError): Policy(0,2)
    def test_invalid_observation(self):
        with self.assertRaises(ValueError): apply(State(),-1,Outcome.SUCCESS)

class ScheduleTests(unittest.TestCase):
    def test_utc_floor(self):
        now = datetime(2026,12,15,14,38,tzinfo=timezone(timedelta(hours=5,minutes=30)))
        self.assertEqual(due_slot(now,3600),datetime(2026,12,15,9,tzinfo=timezone.utc))
    def test_offset(self):
        now = datetime(2026,12,15,9,8,tzinfo=timezone.utc)
        self.assertEqual(due_slot(now,3600,offset_seconds=420).minute,7)
    def test_naive_rejected(self):
        with self.assertRaises(ValueError): due_slot(datetime(2026,12,15),3600)
    def test_bad_interval(self):
        with self.assertRaises(ValueError): due_slot(datetime.now(timezone.utc),0)

class SecurityTests(unittest.TestCase):
    def test_key(self):
        key=issue_key(); pepper=b'x'*32
        self.assertEqual(len(key),46)
        digest=key_digest(key,pepper)
        self.assertTrue(verify_key(key,pepper,digest))
        self.assertFalse(verify_key(issue_key(),pepper,digest))
        self.assertFalse(verify_key(key,b'y'*32,digest))
        self.assertFalse(verify_key('bad',pepper,digest))
    def test_short_pepper(self):
        with self.assertRaises(ValueError): key_digest(issue_key(),b'x')
    def test_target_allowed(self):
        self.assertEqual(target_host('https://example.com:443/health',['example.com']),'example.com')
    def test_target_rejections(self):
        for url in ['http://example.com','https://example.com:80','https://a@example.com','https://example.com.evil.net','https://example.com/#','https://example.com\\@evil.net','https://example.com\n/','https://127.0.0.1','https://example.com:','https://example.com.']:
            with self.subTest(url=url), self.assertRaises(ValueError): target_host(url,['example.com','127.0.0.1'])
    def test_public_addresses(self):
        self.assertEqual(public_addresses(['8.8.8.8','8.8.8.8']),('8.8.8.8',))
    def test_mixed_dns_rejected(self):
        with self.assertRaises(ValueError): public_addresses(['8.8.8.8','127.0.0.1'])
    def test_bad_addresses(self):
        for addr in ['10.0.0.1','169.254.169.254','100.64.0.1','::1','::ffff:8.8.8.8','224.0.0.1','fe80::1%eth0','64:ff9b::808:808','192.0.2.1']:
            with self.subTest(addr=addr), self.assertRaises(ValueError): public_addresses([addr])
    def test_no_addresses(self):
        with self.assertRaises(ValueError): public_addresses([])
