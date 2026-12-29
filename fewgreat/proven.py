"""The nine tests of a proven business, on its last five or six business years. Sums only: no files, no network.

Input: a list of fiscal years, oldest first, five or six of them (four is the least).
Each year is a dict in one currency, whole numbers, missing items 0 or None:
  sales, operating_income, pretax_income, interest, tax,
  operating_cash, equipment, software, share_pay, depreciation, deals (paid in cash for companies),
  equity, long_debt, short_debt, cash, short_investments, long_investments
Output: nine_tests(years) -> dict(met=0..9, tests=[(name, passed, value, line)...]) or None when a figure needed is missing.

An early reading: when nine months or more of a new fiscal year are reported, put the last twelve months in as
the newest year and drop the oldest. It is shown, but only annual reports move a company up or down.
"""
from statistics import median

def _year(y):
    g = lambda k: y.get(k) or 0
    op, pre = y.get('operating_income'), y.get('pretax_income')
    if op is None and pre is not None:
        op = pre + g('interest')
    if op is None or not y.get('sales') or y['sales'] <= 0:
        return None
    rate = min(max(g('tax') / pre, 0), .35) if pre and pre > 0 else .21
    after_tax = op * (1 - rate) if op > 0 else op
    debt = g('long_debt') + g('short_debt')
    capital = None if y.get('equity') is None else (
        y['equity'] + debt - g('cash') - g('short_investments') - g('long_investments'))
    ret = None
    if capital is not None:
        # almost no capital in the business: the return has no upper limit, count it as 200% (or a loss as -50%)
        ret = (2 if after_tax > 0 else -.5) if capital <= .02 * y['sales'] else max(-.5, min(2, after_tax / capital))
    fcf = g('operating_cash') - g('equipment') - g('software') - g('share_pay')
    put_in = g('equipment') + g('software') - g('depreciation') + g('deals')
    return dict(sales=y['sales'], margin=op / y['sales'], after_tax=after_tax, capital=capital, ret=ret, fcf=fcf,
                put_in=put_in, net_debt=debt - g('cash') - g('short_investments'))

def nine_tests(years):
    Y = [_year(y) for y in years[-6:]]
    if len(Y) < 4 or any(y is None for y in Y):
        return None
    rets = [y['ret'] for y in Y if y['ret'] is not None]
    caps = [y['capital'] for y in Y if y['capital'] is not None]
    if len(rets) < 4 or Y[-1]['ret'] is None:
        return None
    n, a, z = len(Y) - 1, Y[0], Y[-1]
    margins = [y['margin'] for y in Y]
    early, late = (a['fcf'] + Y[1]['fcf']) / 2, (Y[-2]['fcf'] + z['fcf']) / 2
    fcf_growth = None if early <= 0 or late <= 0 else (late / early) ** (1 / max(1, n - 1)) - 1
    rise = z['after_tax'] - a['after_tax']
    money = max(sum(y['put_in'] for y in Y[1:]), caps[-1] - caps[0])
    new = rise / money if money > 0 else (9.99 if rise > 0 else -1)
    debt_years = z['net_debt'] / z['fcf'] if z['fcf'] > 0 else (0 if z['net_debt'] <= 0 else 99)
    sales = (z['sales'] / a['sales']) ** (1 / n) - 1
    bad_years = sum(y['fcf'] <= 0 for y in Y)
    T = [
        ('years without free cash flow', bad_years <= 1, bad_years, 'at most 1'),
        ('return on capital, middle year', median(rets) >= .15, median(rets), '15% or more'),
        ('return on capital, second worst year', sorted(rets)[1] >= .10, sorted(rets)[1], '10% or more'),
        ('sales growth a year', sales >= .05, sales, '5% or more'),
        ('free cash flow growth a year', late > 0 and (early <= 0 or fcf_growth >= .06), fcf_growth, '6% or more'),
        ('net debt in years of free cash flow', z['fcf'] > 0 and debt_years <= 4, debt_years, 'at most 4'),
        ('latest operating margin against its own middle', margins[-1] >= .8 * median(margins), margins[-1] / median(margins) if median(margins) > 0 else None, '80% or more'),
        ('return on new money', new >= .15, new, '15% or more'),
        ('operating margin, middle year', median(margins) >= .08, median(margins), '8% or more'),
    ]
    return dict(met=sum(t[1] for t in T), tests=T)
