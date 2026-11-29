# SPDX-FileCopyrightText: 2026 maninblack
# SPDX-License-Identifier: MIT
"""Bounded developer catalog reader; embedded verbatim in prepare-macos.sh.

Standard library only. The public pin authenticates one immutable catalog record,
not a mutable filename, owner-supplied checksum or Google account name.
"""
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import urllib.error
import urllib.parse
import urllib.request
import public_drive

PIN = {'releaseId': 'sdv-lab-inputs', 'recordSha256': '96d16bdbd93317c71e415ab8f3d4b13a6d01e988c840b5b49bae539721047687', 'lockDigests': {'buildInputs': 'f69665e4218111c3f13f35a8ecd6fe2ecdbc7dd3c6c36c46f650f31c479a77b0', 'simulation': '18769de4641b3b7e2955123094ba7ac983a6af1a734a8fe25c8fd100f3d24e5e'}, 'sourceFiles': {'workspace/build-definition.json': '63732d63b5313969161f6935673fef0f6c768670d561bdfdead9cb92194b7f05', 'workspace/releases/build-plan.json': 'a0c1048a557d90df1eaac175954eec0dc3c33bdba44e03894010e664936b53a6', 'workspace/inputs/build-policy.json': '4d71e1d9f869be5e084e8d4976bdaccafd670275ec8e8c7e97b9ac6bfbde313e', 'workspace/inputs/cache-compatibility.json': '26cebe2e4a854defa2e898651b1ad2a9d8565aef8170b85a762e88548556bfe7', 'workspace/inputs/controller-images.lock.json': 'e62139deb6df31ac21cf2d7594aa07964205f88e10e5cab3b881a432e2ac5d47', 'workspace/inputs/product-inputs.schema.json': '630a051e84a893739cabfa5b875dd5e84f62a26d9387d736fa248b67bb15221e', 'workspace/inputs/runtime-inputs.lock.json': '3e23a2cdf191aea71620485e7bfec488388b155decd25a0e4de67d87b646c13b', 'workspace/inputs/service-inputs.lock.json': 'beda7dd9e3a74882e97d6f5e64369c7468ad53cc2472c2fa9a753b4a9a9ce2ae', 'workspace/inputs/sources.lock.json': '019f478ce882642abe72e728df4875aa39cbd5f60b5a95b3b68cd84aefdd8068', 'workspace/dependencies/carla-macos-arm64-r1.lock.json': '37311be6f3c1a18893bd61a112e42eddb7c457041168845e39a98c7b67ce151f', 'workspace/dependencies/developer-factory41-r1.lock.json': '734927ac6c1f8efaf464884773fca37f117ef8ec96f5107ff17a254e6251fe0f'}}
PUBLIC_PIN = {'url': 'https://raw.githubusercontent.com/alexmaninblack/aosedge-sdv-demo/main/workspace/dependencies/catalog.json', 'releaseId': 'checkpoint-20261129-dropbox', 'recordSha256': '815561a8fa69e49f332900ce522ad6cb4018863969da6684b84f06aa5654cdbb'}
# The public successor keeps the legacy private catalog immutable.
PUBLIC_SOURCE_FILES = {**PIN['sourceFiles'],
    'workspace/releases/build-plan.json': '418e2eec59a44e41382efebbf91d8056c14947cfe884e26261219c21947e3398'}
ROLES = {'buildInputs': {'vehicle-bases', 'factory-image'},
         'simulation': {'carla-runtime', 'host-support', 'gateway-sdk'}}
LIMIT = 1024 * 1024
FOLDER = 'AosEdge SDV Lab Artifacts'
NAME = 'release-index.json'
FIELDS = 'id,name,mimeType,size,sha256Checksum,version,trashed,parents,capabilities(canDownload)'


class CatalogError(Exception):
    def __init__(self, message, code=12):
        super().__init__(message)
        self.code = code


def require(condition, message):
    if not condition:
        raise CatalogError(message)


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(',', ':')).encode()


def digest(value):
    return hashlib.sha256(canonical(value)).hexdigest()


def json_bytes(raw):
    require(len(raw) <= LIMIT, 'Catalog metadata exceeds the supported size.')
    def pairs(rows):
        result = {}
        for key, value in rows:
            require(key not in result, 'Duplicate JSON fields are not supported.')
            result[key] = value
        return result
    return json.loads(raw, object_pairs_hook=pairs)


def identifier(value):
    require(isinstance(value, str) and re.fullmatch('[A-Za-z0-9_-]{10,200}', value), 'Invalid catalog object identity.')
    return value


def safe_path(value):
    path = Path(value)
    require(path.is_absolute() and '..' not in path.parts
            and not any(p.is_symlink() for p in (path, *path.parents)), 'Unsafe preparation file location.')
    return path


def read_local(value):
    path = safe_path(value)
    require(path.is_file() and path.stat().st_size <= LIMIT, 'Prepared release metadata is missing. Run the preparation wizard first.')
    return json_bytes(path.read_bytes())


def source_requirements(public=False):
    """Keep private historical and current public source selections distinct."""
    if not public:
        return PIN
    return {**PIN, 'releaseId': PUBLIC_PIN['releaseId'],
            'recordSha256': PUBLIC_PIN['recordSha256'],
            'sourceFiles': PUBLIC_SOURCE_FILES}


def validate_binding(value, group, public=False):
    if public:
        return public_drive.binding(value, PIN['lockDigests'][group], ROLES[group])
    require(isinstance(value, dict) and set(value) == {'schemaVersion', 'lockDigest', 'folderId', 'files'}
            and type(value['schemaVersion']) is int and value['schemaVersion'] == 1
            and value['lockDigest'] == PIN['lockDigests'][group]
            and isinstance(value['files'], dict) and set(value['files']) == ROLES[group],
            'Input selection is incompatible with this preparation script. Obtain the matching release inputs.')
    identifier(value['folderId'])
    for file_id in value['files'].values():
        identifier(file_id)
    return value


def validate_record(entry, public=False):
    pin = PUBLIC_PIN if public else PIN
    require(isinstance(entry, dict) and entry.get('id') == pin['releaseId']
            and digest(entry) == pin['recordSha256'],
            'The selected release record differs from the trusted source pin. No input selection was saved.')
    require(entry['sourceFiles'] == source_requirements(public)['sourceFiles']
            and set(entry['dependencyGroups']) == set(ROLES),
            'Release source requirements differ.')
    for group, row in entry['dependencyGroups'].items():
        validate_binding(row['binding'], group, public)
        require(set(row['packages']) == ROLES[group], 'Release input list is incomplete.')
        for package in row['packages'].values():
            require(set(package) == {'file', 'bytes', 'sha256'} and type(package['bytes']) is int
                    and package['bytes'] > 0 and re.fullmatch('[a-f0-9]{64}', package['sha256']),
                    'Invalid pinned package identity.')
    return entry


def select_record(catalog, public=False):
    pin = PUBLIC_PIN if public else PIN
    require(isinstance(catalog, dict) and set(catalog) == {'schemaVersion', 'product', 'catalogRevision', 'releases'}
            and type(catalog['schemaVersion']) is int and catalog['schemaVersion'] == 1,
            'Unsupported release catalog format. Download the current launcher from README option 2.')
    require(catalog['product'] == 'aosedge-sdv-lab'
            and type(catalog['catalogRevision']) is int and catalog['catalogRevision'] >= 1
            and isinstance(catalog['releases'], list) and 0 < len(catalog['releases']) <= 1000,
            'Invalid release catalog.')
    ids = []
    for entry in catalog['releases']:
        require(isinstance(entry, dict) and isinstance(entry.get('id'), str), 'Invalid release record.')
        ids.append(entry['id'])
    require(len(set(ids)) == len(ids), 'Duplicate release IDs require release-owner reconciliation.')
    require(pin['releaseId'] in ids,
            'No compatible release is available for this preparation script. Contact the release owner; no newer release was substituted.')
    return validate_record(catalog['releases'][ids.index(pin['releaseId'])], public)


def public_ready():
    require(PUBLIC_PIN['url'] and re.fullmatch('[a-f0-9]{64}', PUBLIC_PIN['recordSha256']),
            'Public release inputs have not been published yet. The release owner must publish the reviewed catalog and enable its source pin. No Google account or JSON path is required from you.')
    if not PUBLIC_PIN['url'].startswith('https://raw.githubusercontent.com/alexmaninblack/aosedge-sdv-demo/'):
        public_drive.link(PUBLIC_PIN['url'])


def public_catalog(client):
    url = PUBLIC_PIN['url']
    if not url.startswith('https://raw.githubusercontent.com/'):
        return client.catalog(url, LIMIT)
    require(url == 'https://raw.githubusercontent.com/alexmaninblack/aosedge-sdv-demo/main/workspace/dependencies/catalog.json',
            'Unsupported source catalog URL.')
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), public_drive.NoRedirect())
    try:
        with opener.open(urllib.request.Request(url, headers={'Accept-Encoding':'identity'}), timeout=20) as response:
            require(response.status == 200, 'Source catalog response differs.')
            raw = response.read(LIMIT + 1)
    except (OSError, urllib.error.URLError):
        raise CatalogError('Source dependency catalog unavailable; no different release was substituted.') from None
    require(0 < len(raw) <= LIMIT, 'Source catalog size invalid.')
    return raw


def public_discover():
    public_ready()
    client = public_drive.Client()
    record = select_record(json_bytes(public_catalog(client)), public=True)
    for row in record['dependencyGroups'].values():
        for role, url in row['binding']['files'].items():
            client.probe(url, row['packages'][role])
    return record


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


class Client:
    def __init__(self, gcloud, account):
        require(re.fullmatch(r'[^\s@]+@[^\s@]+\.[^\s@]+', account or ''), 'Google account is missing or invalid.')
        try:
            result = subprocess.run([gcloud, 'auth', 'print-access-token', '--account=' + account],
                                    capture_output=True, text=True, timeout=60,
                                    env={**os.environ, 'CLOUDSDK_CORE_DISABLE_FILE_LOGGING': 'true'})
        except (OSError, subprocess.TimeoutExpired):
            raise CatalogError('Google CLI did not respond. Check connectivity; no new login was started.') from None
        if result.returncode:
            if any(word in result.stderr.lower() for word in ('auth login', 'invalid_grant', 'reauthentication', 'credentials have been revoked')):
                raise CatalogError('Google authorization is missing or expired.', 10)
            raise CatalogError('Google token refresh failed. Check connectivity/CLI; existing authorization was preserved.')
        self.token = result.stdout.strip()
        require(0 < len(self.token) <= 4096 and not any(c.isspace() for c in self.token), 'Google CLI returned an invalid authorization response.')
        self.opener = urllib.request.build_opener(NoRedirect())
        require(self.get('about?fields=user(emailAddress)')['user']['emailAddress'].lower() == account.lower(),
                'Google account differs from the selected account.')

    def raw(self, relative, limit=65536):
        # All paths are assembled here from fixed strings and validated IDs.
        request = urllib.request.Request('https://www.googleapis.com/drive/v3/' + relative,
            headers={'Authorization': 'Bearer ' + self.token, 'Accept-Encoding': 'identity'})
        try:
            with self.opener.open(request, timeout=20) as response:
                raw = response.read(limit + 1)
            require(len(raw) <= limit, 'Drive metadata exceeds the supported size.')
            return raw
        except urllib.error.HTTPError as error:
            if error.code == 401:
                raise CatalogError('Google authorization needs renewal.', 10) from None
            reason = ''
            try:
                reason = json_bytes(error.read(65536))['error']['errors'][0]['reason']
            except (ValueError, KeyError, TypeError, IndexError, CatalogError):
                pass
            if error.code == 403 and reason == 'insufficientPermissions':
                raise CatalogError('Existing Google authorization does not include Drive access.', 11) from None
            raise CatalogError('Drive access check failed (HTTP %s). Ask the release owner to grant this Google account access to the SDV Lab catalog and inputs. No archive was downloaded.' % error.code) from None
        except (OSError, urllib.error.URLError):
            raise CatalogError('Drive could not be reached. Check connectivity and rerun; existing authorization was preserved.') from None

    def get(self, relative):
        return json_bytes(self.raw(relative))

    def metadata(self, file_id):
        return self.get('files/' + identifier(file_id) + '?supportsAllDrives=true&fields=' + FIELDS)

    def unique(self, query, label):
        result = self.get('files?' + urllib.parse.urlencode({
            'q': query, 'pageSize': 2, 'includeItemsFromAllDrives': 'true', 'supportsAllDrives': 'true',
            'fields': 'nextPageToken,incompleteSearch,files(' + FIELDS + ')'}))
        require(not result.get('nextPageToken') and not result.get('incompleteSearch')
                and len(result['files']) <= 1, 'Ambiguous ' + label + '. Ask the release owner to reconcile duplicates; none was selected.')
        require(len(result['files']) == 1, 'The SDV Lab ' + label + ' is not available to this account. Ask the release owner for access; no JSON file is required from you.')
        row = result['files'][0]
        identifier(row['id'])
        return row

    def discover(self):
        folder = self.unique("name = '" + FOLDER + "' and mimeType = 'application/vnd.google-apps.folder' and trashed = false", 'artifact folder')
        row = self.unique("'" + folder['id'] + "' in parents and name = '" + NAME + "' and trashed = false", 'release catalog')
        require(row['name'] == NAME and row['mimeType'] == 'application/json'
                and not row.get('trashed', True) and folder['id'] in row.get('parents', [])
                and row.get('capabilities', {}).get('canDownload') is True
                and 0 < int(row['size']) <= LIMIT and re.fullmatch('[a-f0-9]{64}', row['sha256Checksum']),
                'The release catalog is not a readable bounded JSON file.')
        raw = self.raw('files/' + identifier(row['id']) + '?alt=media&supportsAllDrives=true', LIMIT)
        require(len(raw) == int(row['size']) and hashlib.sha256(raw).hexdigest() == row['sha256Checksum'], 'Release catalog transfer checksum differs.')
        after = self.metadata(row['id'])
        require(all(after.get(k) == row.get(k) for k in ('id', 'name', 'mimeType', 'size', 'sha256Checksum', 'version', 'parents', 'trashed')),
                'Release catalog changed during discovery. Rerun the wizard; no selection was saved.')
        return select_record(json_bytes(raw))

    def check_inputs(self, bindings, record=None):
        for group, binding in bindings.items():
            folder = self.metadata(binding['folderId'])
            require(folder['mimeType'] == 'application/vnd.google-apps.folder' and not folder.get('trashed', True), 'Input folder is unavailable.')
            for role, file_id in binding['files'].items():
                row = self.metadata(file_id)
                require(row['id'] == file_id and not row.get('trashed', True)
                        and binding['folderId'] in row.get('parents', [])
                        and row.get('capabilities', {}).get('canDownload') is True, 'An input is not downloadable from its declared folder. Ask the release owner for access.')
                if record:
                    expected = record['dependencyGroups'][group]['packages'][role]
                    require(row['name'] == expected['file'] and int(row['size']) == expected['bytes']
                            and row['sha256Checksum'] == expected['sha256'], 'An input no longer matches its release. Contact the release owner; no archive was downloaded.')


def private_directory(path, create=False):
    path = safe_path(path)
    if create:
        path.mkdir(mode=0o700, exist_ok=True)
    info = path.stat()
    require(stat.S_ISDIR(info.st_mode) and info.st_uid == os.getuid() and stat.S_IMODE(info.st_mode) == 0o700, 'Unsafe catalog state directory.')
    return path


def save_generation(state, record, public=False):
    parent = private_directory(state)
    for part in ('catalog', (PUBLIC_PIN if public else PIN)['recordSha256']):
        parent = private_directory(parent / part, create=True)
    target = safe_path(parent / ('public' if public else 'automatic' if record else 'manual'))
    files = {'source-requirements.json': source_requirements(public)}
    if record:
        files.update({'release.json': record,
                      'developer-inputs.drive.json': record['dependencyGroups']['buildInputs']['binding'],
                      'simulation-inputs.drive.json': record['dependencyGroups']['simulation']['binding']})
    if target.exists():
        private_directory(target)
        require({p.name for p in target.iterdir()} == set(files), 'Prepared catalog files are incomplete or unexpected; preserved for inspection.')
        for name, value in files.items():
            path = safe_path(target/name)
            info = path.stat()
            require(info.st_uid == os.getuid() and info.st_nlink == 1 and stat.S_IMODE(info.st_mode) == 0o600
                    and read_local(path) == value, 'Prepared catalog files changed; preserved for inspection.')
        return
    temporary = Path(tempfile.mkdtemp(prefix='.pending-', dir=parent))
    try:
        for name, value in files.items():
            fd = os.open(temporary/name, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            with os.fdopen(fd, 'wb') as stream:
                stream.write(canonical(value) + b'\n')
        os.rename(temporary, target)
    finally:
        if temporary.exists():
            shutil.rmtree(temporary)  # This invocation's small generated directory only.


def source_check(receipt, root):
    selected = read_local(receipt)
    require(isinstance(selected, dict), 'Prepared source selection must be an object.')
    expected_pin = source_requirements(selected.get('releaseId') == PUBLIC_PIN['releaseId'])
    require(selected == expected_pin, 'Prepared source selection differs. Rerun the current preparation script before building.')
    for name, expected in expected_pin['sourceFiles'].items():
        path = safe_path(Path(root)/name)
        require(path.is_file() and path.stat().st_size <= LIMIT and hashlib.sha256(path.read_bytes()).hexdigest() == expected,
                'Cloned source requirements differ from the prepared release. Stop here and rerun preparation for matching sources; do not download or build inputs.')
    print('Source compatibility: PASS — cloned dependency records and producer plan match the prepared release.')


def main(args):
    if len(args) == 2 and args[0] == '--check-source':
        source_check(args[1], Path(__file__).resolve().parents[1])
        return 0
    if args == ['--requirements']:
        print(json.dumps(PIN, sort_keys=True))
        return 0
    # Seven arguments retain the historical private helper interface; the
    # current wizard always supplies the explicit eighth transport argument.
    require(len(args) in (7, 8), 'Invalid catalog helper invocation.')
    gcloud, account, build, simulation, mode, state, advanced = args[:7]
    transport = args[7] if len(args) == 8 else 'private'
    require(transport in ('public', 'private'), 'Invalid catalog transport.')
    public = transport == 'public'
    require(mode in ('local', 'remote') and advanced in ('yes', 'no'), 'Invalid catalog check mode.')
    require(not (public and advanced == 'yes'), 'Manual bindings require explicit private-inputs mode.')
    record = None
    if advanced == 'yes':
        bindings = {g: validate_binding(read_local(p), g) for g, p in (('buildInputs', build), ('simulation', simulation))}
    elif mode == 'local':
        if public:
            public_ready()
        generation = safe_path(Path(state)/'catalog'/(PUBLIC_PIN if public else PIN)['recordSha256']/('public' if public else 'automatic'))
        record = validate_record(read_local(generation/'release.json'), public)
        bindings = {g: validate_binding(read_local(p), g, public) for g, p in (('buildInputs', build), ('simulation', simulation))}
        require(all(v == record['dependencyGroups'][g]['binding'] for g, v in bindings.items()), 'Prepared bindings differ from the trusted release.')
    if mode == 'local':
        print('Input file structure checked; Drive access is not checked in --check mode.')
        return 0
    if public:
        print('Checking the compatible public SDV Lab release (no Google login)…')
        record = public_discover()
        save_generation(state, record, public=True)
        print('Selected build plan: ' + record['productVersion'] + ' — engineering candidate (not qualified).')
        print('Public catalog pin verified; all five input links/lengths checked. No archives downloaded; complete SHA-256 verification happens during acquisition.')
        return 0
    client = Client(gcloud, account)
    if advanced == 'no':
        print('Finding compatible SDV Lab release…')
        record = client.discover()
        bindings = {g: row['binding'] for g, row in record['dependencyGroups'].items()}
    client.check_inputs(bindings, record)
    save_generation(state, record)
    if record:
        print('Selected build plan: ' + record['productVersion'] + ' — source-Factory engineering candidate (not qualified).')
        print('CARLA, controller base and supporting inputs: available. Input files prepared automatically.')
    print('Drive account and access to all five inputs checked (metadata only; no archives downloaded).')
    return 0


if __name__ == '__main__':
    try:
        sys.exit(main(sys.argv[1:]))
    except public_drive.PublicDriveError as error:
        print(str(error))
        sys.exit(12)
    except CatalogError as error:
        print(str(error))
        sys.exit(error.code)
    except (ValueError, KeyError, TypeError, IndexError, OSError, RecursionError):
        print('Catalog preparation failed: malformed metadata or unavailable local state. No archive was downloaded; existing files were preserved.')
        sys.exit(12)
