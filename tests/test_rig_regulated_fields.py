"""regulated_class and min_age (founder, 26 Nov 2026): any industry, explicit store fields only.

Class codes come from rigbox/regulated_classes.json; the code names no industry. Values
come only from the store's own column, Shopify metafield or WooCommerce meta key.
"""
import inspect
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'agents/rig'))
sys.path.insert(0, str(ROOT / 'agents/_chassis'))
from rigbox import regulated
from rigbox.catalogue import parse_products_csv
from rigbox.feeds import catalogue as feed_catalogue
from rigbox.feeds.catalogue import map_catalogue, suggest_mapping
from rigbox.feeds.mapper import map_shopify, map_woocommerce
from rigbox.regulated import RegulatedError, load_classes, merged_regulated

import test_rig_feeds_retailer as feeds_base

HEADER = 'sku,name,brand,category,price,currency,image_url,active'
ROW = 'A-1,Invented item,Invented,Parts,10,USD,https://img.example/a.png,yes'
SEEDED = ['firearm', 'firearm_precursor_part', 'ammunition', 'alcohol', 'tobacco', 'vape', 'hemp_thc', 'cannabis']
AGE_REASON = 'min_age must be empty or whole years from 1 to 120'
CLASS_REASON = 'regulated_class must be empty or one of the listed class codes'


def sheet(extra_header='', *cells):
    head = HEADER + (',' + extra_header if extra_header else '')
    lines = [head] + [ROW.replace('A-1', f'A-{n}') + (',' + cell if extra_header else '') for n, cell in enumerate(cells, 1)]
    return '\n'.join(lines) + '\n'


# --- class list is data -------------------------------------------------------

def test_class_list_is_loaded_from_the_data_file_with_the_seeded_codes():
    data = json.loads(regulated.CLASSES_PATH.read_text())
    assert [entry['code'] for entry in data['classes']] == SEEDED
    assert list(regulated.CLASSES) == SEEDED
    assert all(set(entry) == {'code', 'name', 'parent'} for entry in data['classes'])
    assert all(entry['parent'] is None or entry['parent'] in SEEDED for entry in data['classes'])


def test_a_class_added_to_the_data_file_is_accepted_without_code_changes(tmp_path, monkeypatch):
    path = tmp_path / 'classes.json'
    path.write_text(json.dumps({'classes': [{'code': 'invented_class', 'name': 'Invented', 'parent': None},
                                            {'code': 'invented_child', 'name': 'Child', 'parent': 'invented_class'}]}))
    monkeypatch.setattr(regulated, 'CLASSES', load_classes(path))
    parsed = parse_products_csv(sheet('regulated_class', 'invented_child', SEEDED[0]))
    assert parsed['rejected'] == [{'row': 3, 'reason': CLASS_REASON}]
    parsed = parse_products_csv(sheet('regulated_class', 'invented_child'))
    assert parsed['rows'][0]['regulated_class'] == 'invented_child'


@pytest.mark.parametrize('classes', [
    [], [{'code': 'a', 'name': 'A', 'parent': None}, {'code': 'a', 'name': 'Again', 'parent': None}],
    [{'code': 'Upper', 'name': 'A', 'parent': None}], [{'code': 'a', 'name': 'A', 'parent': 'missing'}],
    [{'code': 'a', 'name': 'A', 'parent': 'b'}, {'code': 'b', 'name': 'B', 'parent': 'a'}],
    [{'code': 'a', 'name': '', 'parent': None}], [{'code': 'a', 'name': 'A'}],
])
def test_a_malformed_class_list_is_refused(tmp_path, classes):
    path = tmp_path / 'classes.json'
    path.write_text(json.dumps({'classes': classes}))
    with pytest.raises(ValueError):
        load_classes(path)


def test_the_code_paths_name_no_industry():
    names = [entry['name'].lower() for entry in json.loads(regulated.CLASSES_PATH.read_text())['classes']]
    words = set(SEEDED) | set(names) | {'ffl', 'gun', 'liquor', 'beer', 'wine', 'cigarette', 'nicotine', 'thc', 'weed'}
    sources = [inspect.getsource(regulated).lower(), inspect.getsource(feed_catalogue.store_fields).lower()]
    for source in sources:
        assert [word for word in sorted(words) if word in source] == []


# --- CSV import -----------------------------------------------------------------

def test_import_without_the_fields_sets_nothing_and_an_ordinary_product_reads_empty():
    row = parse_products_csv(HEADER + '\n' + ROW + '\n')['rows'][0]
    assert 'regulated_class' not in row and 'min_age' not in row
    assert merged_regulated(None, row) == (None, None)
    parsed = parse_products_csv(sheet('regulated_class,min_age', ','))  # Empty cells: an ordinary product.
    assert parsed['rejected'] == []
    assert (parsed['rows'][0]['regulated_class'], parsed['rows'][0]['min_age']) == (None, None)


@pytest.mark.parametrize('code', SEEDED + [' Alcohol ', 'VAPE'])
def test_import_with_a_listed_class(code):
    parsed = parse_products_csv(sheet('regulated_class,min_age', code + ',21'))
    assert parsed['rejected'] == []
    assert (parsed['rows'][0]['regulated_class'], parsed['rows'][0]['min_age']) == (code.strip().lower(), 21)


@pytest.mark.parametrize('code', ['spirits', 'firearms', 'fire arm', 'none', 'machine_gun', '1', 'firearm;drop'])
def test_an_unknown_class_is_refused_with_the_row_named(code):
    parsed = parse_products_csv(sheet('regulated_class', 'alcohol', code))
    assert parsed['rows'] == []
    assert parsed['rejected'] == [{'row': 3, 'reason': CLASS_REASON}]


@pytest.mark.parametrize('age,expected', [('1', 1), ('18', 18), ('21', 21), (' 19 ', 19), ('120', 120), ('', None)])
def test_min_age_accepts_whole_years_inside_the_bounds(age, expected):
    parsed = parse_products_csv(sheet('min_age', age))
    assert parsed['rejected'] == []
    assert parsed['rows'][0]['min_age'] == expected


@pytest.mark.parametrize('age', ['0', '121', '-1', '21.5', '21.0', '2e1', 'abc', 'eighteen', '1000', '+21'])
def test_min_age_outside_the_bounds_or_not_whole_years_is_refused(age):
    parsed = parse_products_csv(sheet('min_age', '21', age))
    assert parsed['rows'] == []
    assert parsed['rejected'] == [{'row': 3, 'reason': AGE_REASON}]


def test_min_age_bounds_on_direct_values():
    assert regulated.age_years(1) == 1 and regulated.age_years(120) == 120 and regulated.age_years(None) is None
    for value in (0, 121, True, 21.0, [21], {'age': 21}):
        with pytest.raises(RegulatedError):
            regulated.age_years(value)


def test_nothing_is_guessed_from_title_description_category_or_attributes():
    text = (HEADER + ',attributes,description\n'
            'G-1,Whisky 21+ only alcohol,Invented,Alcohol,50,USD,https://img.example/g.png,yes,'
            '"{""regulated_class"": ""alcohol"", ""min_age"": 21}",Age 21 and over; tobacco and vape\n')
    row = parse_products_csv(text)['rows'][0]
    assert 'regulated_class' not in row and 'min_age' not in row
    contents = ('sku,name,brand,category,price,image_url,class,age,restricted\n'
                'F-1,Alcohol item,Invented,Alcohol,10,https://img.example/1.png,alcohol,21,yes\n')
    record = {'format': 'csv', 'currency': 'USD', 'encoding': 'text'}
    columns = suggest_mapping(record, contents)['columns']
    assert 'regulated_class' not in columns and 'min_age' not in columns
    mapped = map_catalogue(record, contents)['rows'][0]
    assert 'regulated_class' not in mapped and 'min_age' not in mapped


def test_mapped_feed_reads_explicit_columns_and_names_refused_rows():
    contents = ('sku,name,brand,category,price,image_url,Store Class,Store Age\n'
                'F-1,Item one,Invented,Parts,10,https://img.example/1.png,tobacco,21\n'
                'F-2,Item two,Invented,Parts,10,https://img.example/2.png,,\n')
    record = {'format': 'csv', 'currency': 'USD', 'encoding': 'text',
              'columns': {'regulated_class': 'Store Class', 'min_age': 'Store Age'}}
    mapped = map_catalogue(record, contents)
    assert mapped['rejected'] == []
    assert [(r['sku'], r['regulated_class'], r['min_age']) for r in mapped['rows']] == [('F-1', 'tobacco', 21), ('F-2', None, None)]
    bad = contents + 'F-3,Item three,Invented,Parts,10,https://img.example/3.png,spirits,21\n'
    bad += 'F-4,Item four,Invented,Parts,10,https://img.example/4.png,alcohol,17.5\n'
    refused = map_catalogue(record, bad)
    assert refused['rows'] == []
    assert refused['rejected'] == [{'row': 3, 'reason': CLASS_REASON}, {'row': 4, 'reason': AGE_REASON}]
    named = 'sku,name,brand,category,price,image_url,regulated_class,min_age\nN-1,Item,Invented,Parts,10,https://img.example/n.png,vape,21\n'
    plain = {'format': 'csv', 'currency': 'USD', 'encoding': 'text'}
    assert suggest_mapping(plain, named)['columns']['regulated_class'] == 'regulated_class'
    assert map_catalogue(plain, named)['rows'][0]['min_age'] == 21


# --- store sync: Shopify metafields, WooCommerce meta keys -------------------------

def _shopify(metafields=None, variant_metafields=None, title='Invented whisky 21+'):
    variant = {'sku': 'S-1', 'price': '10.00'}
    if variant_metafields is not None:
        variant['metafields'] = variant_metafields
    item = {'title': title, 'vendor': 'Invented', 'product_type': 'Alcohol', 'status': 'active', 'handle': 'item',
            'images': [{'src': 'https://img.example/s.png'}], 'body_html': 'Alcohol. 21 and over.', 'variants': [variant]}
    if metafields is not None:
        item['metafields'] = metafields
    return json.dumps({'products': [item]})


SHOP_COLUMNS = {'regulated_class': 'metafields.store.class_code', 'min_age': 'metafields.store.age'}


def test_shopify_metafields_named_by_the_store_are_mapped():
    body = _shopify([{'namespace': 'store', 'key': 'class_code', 'value': 'alcohol'},
                     {'namespace': 'store', 'key': 'age', 'value': 21},
                     {'namespace': 'other', 'key': 'age', 'value': 99}])
    record = {'format': 'shopify', 'currency': 'USD', 'encoding': 'text', 'columns': SHOP_COLUMNS}
    assert {'metafields.store.class_code', 'metafields.store.age'} <= set(suggest_mapping(record, body)['fields'])
    row = map_catalogue(record, body)['rows'][0]
    assert (row['regulated_class'], row['min_age']) == ('alcohol', 21)
    # A variant's own metafield wins over the product's.
    body = _shopify([{'namespace': 'store', 'key': 'age', 'value': '21'}], [{'namespace': 'store', 'key': 'age', 'value': '18'}])
    row = map_catalogue(record, body)['rows'][0]
    assert (row['regulated_class'], row['min_age']) == (None, 18)


def test_shopify_without_named_metafields_never_guesses():
    body = _shopify([{'namespace': 'custom', 'key': 'regulated_class', 'value': 'alcohol'}])
    record = {'format': 'shopify', 'currency': 'USD', 'encoding': 'text', 'columns': {'sku': 'sku'}}
    row = map_catalogue(record, body)['rows'][0]
    assert 'regulated_class' not in row and 'min_age' not in row
    # The unmapped Shopify and WooCommerce paths have no store-set names, so set nothing.
    unmapped = map_shopify(body, 'USD')['rows'][0]
    assert 'regulated_class' not in unmapped and 'min_age' not in unmapped
    woo = map_woocommerce(json.dumps([{'sku': 'W-1', 'name': 'Wine 21+', 'price': '9', 'brands': [{'name': 'Invented'}],
        'categories': [{'name': 'Alcohol'}], 'images': [{'src': 'https://img.example/w.png'}],
        'meta_data': [{'key': 'regulated_class', 'value': 'alcohol'}]}]), 'USD')['rows'][0]
    assert 'regulated_class' not in woo and 'min_age' not in woo


def test_shopify_unknown_metafield_class_or_conflicting_values_are_refused():
    record = {'format': 'shopify', 'currency': 'USD', 'encoding': 'text', 'columns': SHOP_COLUMNS}
    refused = map_catalogue(record, _shopify([{'namespace': 'store', 'key': 'class_code', 'value': 'spirits'}]))
    assert refused['rows'] == [] and refused['rejected'] == [{'row': 1, 'reason': CLASS_REASON}]
    with pytest.raises(ValueError):
        map_catalogue(record, _shopify([{'namespace': 'store', 'key': 'age', 'value': '18'},
                                        {'namespace': 'store', 'key': 'age', 'value': '21'}]))
    with pytest.raises(ValueError):
        map_catalogue(record, _shopify([{'namespace': 'store', 'key': 'age', 'value': {'years': 21}}]))


def _woo(meta):
    return json.dumps([{'sku': 'W-1', 'name': 'Invented item', 'price': '9', 'brands': [{'name': 'Invented'}],
                        'categories': [{'name': 'Parts'}], 'images': [{'src': 'https://img.example/w.png'}],
                        'status': 'publish', 'meta_data': meta}])


def test_woocommerce_meta_keys_named_by_the_store_are_mapped():
    record = {'format': 'woocommerce', 'currency': 'USD', 'encoding': 'text',
              'columns': {'regulated_class': 'meta_data._store_class', 'min_age': 'meta_data._store_age'}}
    body = _woo([{'id': 1, 'key': '_store_class', 'value': 'hemp_thc'}, {'id': 2, 'key': '_store_age', 'value': '21'},
                 {'id': 3, 'key': '_unrelated', 'value': ['ignored']}, {'id': 4, 'key': '_store_age', 'value': '21'}])
    row = map_catalogue(record, body)['rows'][0]
    assert (row['regulated_class'], row['min_age']) == ('hemp_thc', 21)
    # A product without the store's meta key is an ordinary product.
    row = map_catalogue(record, _woo([]))['rows'][0]
    assert (row['regulated_class'], row['min_age']) == (None, None)
    refused = map_catalogue(record, _woo([{'key': '_store_age', 'value': '0'}]))
    assert refused['rejected'] == [{'row': 1, 'reason': AGE_REASON}]


@pytest.mark.asyncio
async def test_store_sync_through_the_existing_import_path():
    retailer = await feeds_base.prepared()
    body = _shopify([{'namespace': 'store', 'key': 'class_code', 'value': 'ammunition'},
                     {'namespace': 'store', 'key': 'age', 'value': '21'}])
    data = {'provider': 'shopify', 'site': feeds_base.SITE, 'feed_id': 'shop', 'format': 'json', 'currency': 'USD',
            'country': 'US', 'price_basis': 'selling', 'encoding': 'text', 'contents': body, 'columns': SHOP_COLUMNS}
    result = await retailer.import_file(feeds_base.TENANT, data)
    assert result['ok'] is True, result
    product = (await retailer.store.products(feeds_base.TENANT))[0]
    assert (product['regulated_class'], product['min_age']) == ('ammunition', 21)
    shown = await retailer.service.product(feeds_base.TENANT, 'S-1')
    assert (shown['regulated_class'], shown['min_age'], shown['requires_ffl'], shown['item_class']) == ('ammunition', 21, False, 'none')
    assert await retailer.store.products(feeds_base.OTHER) == []
