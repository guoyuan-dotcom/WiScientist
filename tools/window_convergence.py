"""Shared syntactic A2 schema, used at registration, E4 and Phase B."""
import math


PLAN_EXAMPLE = '{"window_convergence_plan": {"radii": [10, 20], "realizations": [1000, 1000]}}'
FORMS = ('expected either a flat object {radii, realizations, estimates} with equal-length arrays, '
         'or a nonempty list of {point, radii, realizations, estimates} (per-radius values or '
         'scheme -> per-radius {value} objects), or {point, radii, realizations, small, large, difference: {value}}')


def finite(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def positive_array(value):
    return isinstance(value, list) and len(value) >= 2 and all(finite(x) and x > 0 for x in value)


def plan_details(plan):
    if (not isinstance(plan, dict) or not positive_array(plan.get('radii')) or
            len(set(plan['radii'])) != len(plan['radii']) or
            not positive_array(plan.get('realizations')) or
            len(plan['radii']) != len(plan['realizations'])):
        return ['window_convergence_plan: register distinct positive finite radii and '
                'positive realizations per radius; minimal valid shape: ' + PLAN_EXAMPLE]
    return []


def record_details(record, plan=None):
    def error(where, value, reason):
        shape = type(value).__name__
        if isinstance(value, dict):
            shape += ' keys=' + repr(sorted(value))
        elif isinstance(value, list):
            shape += f' length={len(value)}'
        return [f'{where}: found {shape}; {reason}; {FORMS}']

    def estimate(value):
        return finite(value) or isinstance(value, dict) and finite(value.get('value'))

    radii_sets = []
    if isinstance(record, dict):
        arrays = [record.get(k) for k in ('radii', 'realizations', 'estimates')]
        if (not positive_array(arrays[0]) or not positive_array(arrays[1]) or
                not isinstance(arrays[2], list) or not all(finite(x) for x in arrays[2]) or
                len({len(x) for x in arrays}) != 1):
            return error('window_convergence', record, 'arrays must have matching lengths and finite values; radii/realizations must be positive')
        radii_sets.append(arrays[0])
    elif isinstance(record, list) and record:
        for i, item in enumerate(record):
            where = f'window_convergence[{i}]'
            if not isinstance(item, dict):
                return error(where, item, 'per-point entry must be an object')
            radii = item.get('radii')
            if not isinstance(item.get('point'), str) or not item['point'].strip() or not positive_array(radii):
                return error(where, item, 'point and at least two positive finite radii are required')
            counts = item.get('realizations')
            if not (finite(counts) and counts > 0 or
                    positive_array(counts) and len(counts) == len(radii)):
                return error(where, item, 'realizations must be positive or an array matching radii')
            estimates = item.get('estimates')
            if isinstance(estimates, list):
                valid = len(estimates) == len(radii) and all(estimate(x) for x in estimates)
            elif isinstance(estimates, dict) and estimates:
                # Named radii may include an additional full-sphere reference.
                valid = all(isinstance(values, (dict, list)) and len(values) >= len(radii) and
                            all(isinstance(x, dict) and finite(x.get('value')) for x in
                                (values.values() if isinstance(values, dict) else values))
                            for values in estimates.values())
            else:
                valid = (len(radii) == 2 and estimate(item.get('small')) and estimate(item.get('large'))
                         and isinstance(item.get('difference'), dict) and finite(item['difference'].get('value')))
            if not valid:
                return error(where, item, 'malformed per-radius estimates or small/large/difference')
            radii_sets.append(radii)
    else:
        return error('window_convergence', record, 'missing or malformed A2 record')
    if plan is not None:
        problems = plan_details(plan)
        if problems:
            return problems
        for i, radii in enumerate(radii_sets):
            if not all(any(math.isclose(r, expected, rel_tol=1e-12, abs_tol=0) for r in radii)
                       for expected in plan['radii']):
                return error(f'window_convergence[{i}]', record,
                             f'record does not cover planned radii {plan["radii"]}')
    return []
