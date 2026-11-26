"""Read existing orders in the configured client's Rig room. No checkout or write."""
import http.client
import json
import os
from uuid import UUID


def check(orders):
    reviewed = 0
    for order in orders:
        if not order['payment_confirmed']:
            continue
        review = order.get('jurisdiction')
        restricted = any(line.get('regulated_class') or line.get('min_age') for line in order['lines'])
        if not (review or restricted):
            continue
        if not review or not review.get('held_at'):
            raise ValueError('Missing paid-order hold evidence')
        status = review['status']
        if status in ('pending', 'awaiting_store', 'blocked'):
            if order['state'] != 'held_jurisdiction_check':
                raise ValueError('Order left its hold without a pass')
            if status == 'blocked' and not (review.get('reason') and review.get('store_alert') == 'cancel_or_refund'):
                raise ValueError('Blocked order lacks its reason or store alert')
        elif status != 'passed' or not review.get('review') or order['state'] == 'held_jurisdiction_check':
            raise ValueError('Invalid paid-order decision')
        reviewed += 1
    if not reviewed:
        raise ValueError('No real restricted paid order available for verification')
    print(f'Checked the jurisdiction hold on {reviewed} restricted paid order(s).')


def main():
    tenant = UUID(os.environ['RIG_ROOM_TENANT'])
    conn = http.client.HTTPSConnection('rig.tervory.com', timeout=60)
    try:
        conn.request('POST', f'/v1/rig/rooms/{tenant}/v1/rig/admin/commerce/orders', body=b'{}',
                     headers={'X-Rig-Key': os.environ['RIG_ADMIN_KEY'], 'Content-Type': 'application/json'})
        response = conn.getresponse()
        if response.status != 200:
            raise RuntimeError(f'Order read failed with HTTP {response.status}')
        check(json.load(response)['orders'])
    finally:
        conn.close()


if __name__ == '__main__':
    main()
