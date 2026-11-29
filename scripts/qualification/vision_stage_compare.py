#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 maninblack
# SPDX-License-Identifier: MIT
"""Offline comparison of numeric profiles; no target access or product changes."""
import argparse
from bisect import bisect_left
from collections import Counter, defaultdict
import json
from pathlib import Path

from vision_stage_analyze import distribution, rows

NS = 10**9


class Clock:
    """Nearest observed roundtrip interval, not a silently exact clock offset."""
    def __init__(self, samples):
        self.samples = sorted(samples, key=lambda v: v.get('guestNs', v.get('beginNs')))
        self.stamps = [v.get('guestNs', v.get('beginNs')) for v in self.samples]
        if not samples:
            raise ValueError('CLOCK_OBSERVATIONS_REQUIRED')

    def bounds(self, stamp):
        i = bisect_left(self.stamps, stamp)
        choices = range(max(0, i-1), min(len(self.samples), i+1))
        j = min(choices, key=lambda k: abs(self.stamps[k]-stamp))
        sample = self.samples[j]
        return (stamp + sample['hostBeforeNs']-self.stamps[j],
                stamp + sample['hostAfterNs']-self.stamps[j],
                abs(stamp-self.stamps[j])/NS)


class Profile:
    def __init__(self, root):
        self.root = root
        self.hosts = rows(root/'stage-host.jsonl')
        self.guests = rows(root/'stage-guest.jsonl')
        self.clocks = rows(root/'stage-clock.jsonl')
        self.events = rows(root/'stage-events.jsonl')
        self.origin = self.hosts[0]['beginNs']
        self.clock = Clock(self.clocks or self.guests)
        self.metrics = []
        self.groups = defaultdict(dict)
        self.stage_counts = Counter()
        for event in self.events:
            self.groups[event['frame']][event['stage']] = event
            self.stage_counts[event['stage']] += 1
        self.resources = [json.loads(p.read_bytes()) for p in sorted(root.glob('host-resources-*.json'))]
        self._measure()

    def add(self, stage, name, value):
        lo, hi, gap = self.clock.bounds(stage['ns'])
        self.metrics.append(((lo-self.origin)/NS, (hi-self.origin)/NS, gap, name, value))

    def _measure(self):
        for stages in self.groups.values():
            admit, ingress, pair, cal, raw, latest, assess, post, context = (
                stages.get(k) for k in ('ADMIT', 'INGRESS', 'PAIR', 'CALIBRATION', 'RAW',
                                       'LATEST', 'ASSESSMENT', 'POST', 'CONTEXT'))
            if admit:
                self.add(admit, 'camera_admission_validation_ms', admit['durationNs']/1e6)
                if ingress:
                    self.add(admit, 'ingress_complete_to_admission_begin_ms', (admit['beginNs']-ingress['ns'])/1e6)
            if ingress:
                # Includes waiting for a complete frame; not pure wire latency.
                self.add(ingress, 'ingress_frame_call_including_wait_ms', ingress['durationNs']/1e6)
            if pair:
                self.add(pair, 'camera_retention_ms', (pair['beginNs']-pair['receivedNs'])/1e6)
                self.add(pair, 'pair_arrival_interval_ms', (pair['receivedNs']-pair['olderReceivedNs'])/1e6)
                if cal:
                    self.add(cal, 'camera_pair_to_calibration_request_ms', (cal['beginNs']-pair['ns'])/1e6)
            if cal:
                self.add(cal, 'calibration_request_ms', cal['durationNs']/1e6)
            if context:
                self.add(context, 'gateway_context_ms', context['durationNs']/1e6)
            if raw:
                for key in ('total', 'decode', 'preprocess', 'autodrive', 'autosteer', 'autospeed'):
                    if key+'Ms' in raw:
                        self.add(raw, 'perception_'+key+'_ms', raw[key+'Ms'])
                self.add(raw, 'raw_publish_ms', raw['durationNs']/1e6)
                if cal:
                    self.add(raw, 'perception_wall_after_calibration_ms', (raw['beginNs']-cal['ns'])/1e6)
                if latest:
                    self.add(latest, 'raw_publish_to_assessment_read_ms', (latest['beginNs']-raw['ns'])/1e6)
            if assess:
                if 'totalMs' in assess:
                    self.add(assess, 'assessment_algorithm_total_ms', assess['totalMs'])
                self.add(assess, 'assessment_publish_total_ms', assess['durationNs']/1e6)
            if post:
                self.add(post, 'gateway_post_roundtrip_ms', post['durationNs']/1e6)
                self.add(post, 'gateway_post_accepted', int(bool(post.get('accepted'))))
                if pair:
                    self.add(post, 'guest_admission_to_gateway_ack_ms', (post['ns']-pair['receivedNs'])/1e6)

    def cpu(self, start, stop, bracket=False):
        def stamp(v):
            return ((v['hostBeforeNs']+v['hostAfterNs'])/2-self.origin)/NS
        selected = [v for v in self.guests if start <= stamp(v) < stop]
        if bracket:
            before = [v for v in self.guests if stamp(v) <= start]
            after = [v for v in self.guests if stamp(v) >= stop]
            if not before or not after:
                return dict(coverage='NO_COMPLETE_BRACKET')
            selected = [before[-1], after[0]]
        out = dict(samples=len(selected), coverage='BRACKETING_UI_NOT_UI_ONLY' if bracket else 'WITHIN_WINDOW')
        for role in ('perception', 'assessment'):
            values = [(v, v['processes'][role]) for v in selected if role in v['processes']]
            if not values:
                continue
            first, a = values[0]
            last, b = values[-1]
            row = dict(samples=len(values), pidUnchanged=len({p['pid'] for _, p in values}) == 1,
                       memoryMiB=distribution([p['memoryBytes']/1024**2 for _, p in values]),
                       quotaCores=b['cpuQuotaUs']/b['cpuPeriodUs'] if b['cpuQuotaUs'] >= 0 else None)
            elapsed = (last['beginNs']-first['beginNs'])/NS
            if elapsed > 0 and row['pidUnchanged']:
                row.update(fromSeconds=round(stamp(first), 3), toSeconds=round(stamp(last), 3),
                           actualCounterIntervalSeconds=round(elapsed, 3),
                           cpuCores=round((b['cpuStat']['usage_usec']-a['cpuStat']['usage_usec'])/1e6/elapsed, 4),
                           throttledPeriods=b['cpuStat']['nr_throttled']-a['cpuStat']['nr_throttled'],
                           periods=b['cpuStat']['nr_periods']-a['cpuStat']['nr_periods'],
                           throttledUsec=b['cpuStat']['throttled_usec']-a['cpuStat']['throttled_usec'],
                           memoryEventDeltas={k: b['memoryEvents'][k]-a['memoryEvents'][k] for k in b['memoryEvents']})
            out[role] = row
        return out

    def window(self, start, stop):
        metrics = defaultdict(list)
        gaps, halves = [], []
        ambiguous = 0
        for lo, hi, gap, name, value in self.metrics:
            if start <= (lo+hi)/2 < stop:
                metrics[name].append(value)
                gaps.append(gap)
                halves.append((hi-lo)*500)
                ambiguous += lo < start or hi >= stop
        hosts = [v for v in self.hosts if start <= (v['beginNs']-self.origin)/NS < stop]
        ages = [v['captureAgeMs'] for v in hosts if v.get('captureAgeMs') is not None]
        metrics['api_result_age_ms'] = ages
        metrics['api_read_ms'] = [(v['endNs']-v['beginNs'])/1e6 for v in hosts]
        # Host capture is only an interval inferred from the existing API age.
        # Keep API RTT and nearest clock interval; never modify the product age.
        for host in hosts:
            stages = self.groups.get(host.get('frame'), {})
            if host.get('captureAgeMs') is None:
                continue
            capture_low = host['beginNs']-host['captureAgeMs']*1e6
            capture_high = host['endNs']-host['captureAgeMs']*1e6
            for stage, label in (('PAIR', 'capture_to_guest_admission'), ('POST', 'capture_to_gateway_ack')):
                item = stages.get(stage)
                if item is None:
                    continue
                lo, hi, _ = self.clock.bounds(item['receivedNs'] if stage == 'PAIR' else item['ns'])
                metrics[label+'_estimate_ms'].append(((lo+hi)-(capture_low+capture_high))/2e6)
                metrics[label+'_half_interval_ms'].append((hi-lo+capture_high-capture_low)/2e6)
                if stage == 'POST':
                    metrics['api_hold_after_gateway_ack_estimate_ms'].append((host['beginNs']+host['endNs']-lo-hi)/2e6)
        resources = [v for v in self.resources if start <= (v['hostNs']-self.origin)/NS < stop]
        return dict(fromSeconds=round(start, 3), toSeconds=round(stop, 3),
                    metrics={k: distribution(v) for k, v in metrics.items()},
                    apiStates=dict(Counter(v['state'] for v in hosts)),
                    apiReasons=dict(Counter(v.get('reason') for v in hosts)),
                    clockAnchorDistanceSeconds=distribution(gaps), clockHalfRoundtripMs=distribution(halves),
                    metricAssignmentsTouchingWindowBoundary=ambiguous, cpu=self.cpu(start, stop),
                    hostResources=dict(samples=len(resources), swapMiB=distribution([v['swapUsedMiB'] for v in resources]),
                                       swapoutCounters=[v['vmCounters'].get('Swapouts') for v in resources],
                                       compressedOccupiedPages=distribution([v['vmCounters'].get('Pages occupied by compressor') for v in resources])))


def compare(baseline_root, candidate_root):
    baseline, candidate = Profile(baseline_root), Profile(candidate_root)
    ui = json.loads((candidate_root/'stage-ui-result.json').read_bytes())['probes']
    probes = []
    for probe in ui:
        start = (probe['hostBeginNs']-candidate.origin)/NS
        stop = (probe['hostEndNs']-candidate.origin)/NS
        windows = [('before120s', max(0, start-120), start), ('duringUi', start, stop),
                   ('after120s', stop, stop+120)]
        probes.append(dict(index=probe['index'], nativeFreshConfirmed=probe['nativeFreshConfirmed'],
                           outcome=probe['outcome'], beforeApi=probe['before'], afterApi=probe['after'],
                           boundaryApiReadMs=dict(before=(probe['beforeReadEndNs']-probe['beforeReadBeginNs'])/1e6,
                                                  after=(probe['afterReadEndNs']-probe['afterReadBeginNs'])/1e6),
                           windows={label: dict(baseline=baseline.window(a, b), candidate=candidate.window(a, b)) for label, a, b in windows},
                           cpuBracket=dict(baseline=baseline.cpu(start, stop, bracket=True), candidate=candidate.cpu(start, stop, bracket=True)),
                           phases=[dict(name=p['name'], outcome=p['outcome'],
                                        candidate=candidate.window((p['hostBeginNs']-candidate.origin)/NS, (p['hostEndNs']-candidate.origin)/NS),
                                        baseline=baseline.window((p['hostBeginNs']-candidate.origin)/NS, (p['hostEndNs']-candidate.origin)/NS)) for p in probe['phases']]))
    five = [dict(baseline=baseline.window(a, a+300), candidate=candidate.window(a, a+300)) for a in range(0, 2100, 300)]
    return dict(outcome='OFFLINE_STAGE_UI_COMPARISON_NOT_ACCEPTANCE', rootCauseProven=False, productFixApplied=False,
                baseline=baseline_root.name, candidate=candidate_root.name,
                overall=dict(baseline=baseline.window(0, 2100), candidate=candidate.window(0, 2100)),
                fiveMinuteWindows=five, uiProbes=probes,
                limitations=[
                    'Same-guest-clock durations are exact observed intervals; cross-clock assignment uses the nearest observed roundtrip interval.',
                    'Clock half-roundtrip is observation uncertainty, not a proven bound on drift between anchors; anchor distance is retained.',
                    'Stage metrics are assigned by completion timestamp; work can straddle a UI boundary. Submodel timings are not a submodel execution trace.',
                    'Host API and cgroup sampling pause inside the UI probe. Missing during-probe samples are not an outage. Guest stage events continue.',
                    'UI CPU brackets include time outside the UI and cannot identify UI-only CPU usage.',
                    'Cross-clock capture estimates include API read uncertainty and are not pure network latency.',
                    'Three model runtimes overlap; do not sum their medians as serial latency.',
                    'No new uninstrumented reproduction or product change; correlation alone is not causation.'])


def main():
    p = argparse.ArgumentParser()
    p.add_argument('--baseline', type=Path, required=True)
    p.add_argument('--candidate', type=Path, required=True)
    args = p.parse_args()
    result = compare(args.baseline, args.candidate)
    import remote_harness as h
    h.atomic(args.candidate/'comparison-summary.json', result)
    print(json.dumps(dict(outcome=result['outcome'], saved=str(args.candidate/'comparison-summary.json'),
                          rootCauseProven=False, probes=len(result['uiProbes']))))


if __name__ == '__main__':
    main()
