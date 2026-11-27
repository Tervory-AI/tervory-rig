"""Verify existing restricted paid orders at the configured real client."""
import http.client
import json
import os
from uuid import UUID


def main():
    tenant = str(UUID(os.environ['RIG_ROOM_TENANT']))
    site = os.environ['SITE_NAME'].strip().lower()
    target = {'tenant_id': tenant, 'site': site}
    conn = http.client.HTTPSConnection('rig.tervory.com', timeout=90)
    try:
        conn.request('POST', f'/v1/rig/rooms/{tenant}/v1/rig/admin/commerce/jurisdiction-proof',
                     body=json.dumps(target), headers={'X-Rig-Key': os.environ['RIG_ADMIN_KEY'],
                                                       'Content-Type': 'application/json'})
        response = conn.getresponse()
        if response.status != 200:
            raise RuntimeError(f'Jurisdiction proof failed with HTTP {response.status}')
        proof = json.load(response)
        if (any(proof.get(k) != v for k, v in target.items()) or type(proof.get('checked')) is not int
                or proof['checked'] < 1):
            raise RuntimeError('Verified paid-order evidence is missing for the configured client')
        print(f"Verified {proof['checked']} restricted paid order(s) for {site}.")
    finally:
        conn.close()


if __name__ == '__main__':
    main()
