"""Handoff between a Trino-connected terminal and a disconnected local report."""
from contextlib import contextmanager
from getpass import getpass
import hashlib
import os
from pathlib import Path
import sys

from .collect import save
from .scan import read
from .report import RULESET

INPUTS = {
    'snapshots.json', 'definitions.json', 'bindings.json', 'axes.json', 'axis_defs.json',
    'population.json', 'enum.json', 'cat_flags.json', 'measure_pack.json', 'sizes.json',
    'origins.json', 'charts.json',
}
REPORTS = {'review_context.csv','summary.json', 'summary.md', 'report.html', 'cards.csv', 'fields.csv',
           'disputed_cards.csv', 'disputed_fields.csv', 'recommendations_cards.csv',
           'recommendations_fields.csv'}
CONFIG_KEYS = ('TRINO_HOST', 'TRINO_USER', 'TRINO_HTTP_SCHEME', 'TRINO_PORT',
               'TRINO_AUTH', 'TRINO_CATALOG', 'TRINO_SCHEMA', 'TRINO_CA_BUNDLE')


def configure(home):
    """Remember only connection parameters. Never persist a password or token."""
    def ask(label, default=''):
        suffix = f' [{default}]' if default else ''
        return input(label + suffix + ' > ').strip() or default

    host = ask('Хост Trino без схемы или адрес локального прокси')
    user = ask('Пользователь Trino')
    scheme = ask('Протокол https или http', 'https').lower()
    port = ask('Порт', '443' if scheme == 'https' else '8080')
    method = ask('Вход oauth, basic или none для локального прокси',
                 'oauth' if scheme == 'https' else 'none').lower()
    if not host or any(c in host for c in '/?#@ ') or not user:
        raise ValueError('Нужны хост без схемы и имя пользователя')
    if not port.isdigit() or not 0 < int(port) < 65536:
        raise ValueError('Проверьте порт')
    if scheme not in ('http', 'https') or method not in ('none', 'oauth', 'basic'):
        raise ValueError('Проверьте протокол и способ входа')
    if scheme != 'https' and method != 'none':
        raise ValueError('Для входа по паролю или OAuth нужен HTTPS')
    settings = dict(TRINO_HOST=host, TRINO_USER=user, TRINO_HTTP_SCHEME=scheme,
                    TRINO_PORT=port, TRINO_AUTH=method)
    home.mkdir(parents=True, exist_ok=True, mode=0o700)
    save(home, 'connection', settings)
    print('Настройки сохранены локально без пароля. Подключение не выполнялось.')


def settings(home):
    if not os.getenv('TRINO_HOST') and (home/'connection.json').is_file():
        config = read(home, 'connection')
        for key in CONFIG_KEYS:
            if config.get(key):
                os.environ.setdefault(key, config[key])
    if not os.getenv('TRINO_HOST') or not os.getenv('TRINO_USER'):
        raise ValueError('Параметры подключения не заданы. Выполните sh run.sh setup')
    if (os.getenv('TRINO_AUTH') == 'basic' and not os.getenv('TRINO_PASSWORD')
            and sys.stdin.isatty()):
        os.environ['TRINO_PASSWORD'] = getpass('Пароль Trino > ')


def digest(path):
    with path.open('rb') as f:
        return hashlib.file_digest(f, 'sha256').hexdigest()


def verify(source, capture=False, include_reports=False):
    state = read(source, 'state')
    mode = state.get('mode')
    if (state.get('status') != 'complete' or
            not (state.get('live') or mode in {'demo', 'live', 'capture'})):
        raise ValueError('Требуется завершённый исходный срез')
    if state.get('ruleset') != RULESET:
        raise ValueError('Для v13 нужен новый срез. При доступе к Trino выполните sh run.sh capture')
    required = set()
    if capture or mode == 'capture':
        if mode != 'capture' or state.get('demo') or not state.get('offline_ready'):
            raise ValueError('Срез не подготовлен для автономной проверки')
        required.update(INPUTS)
        if include_reports:
            required.update(REPORTS)
    manifest = read(source, 'manifest')
    if not required.issubset(manifest) or 'measure_pack.json' not in manifest:
        raise ValueError('Неполный список файлов исходного среза')
    for name in sorted(required or manifest):
        path = source/name
        if name != Path(name).name or path.is_symlink() or not path.is_file():
            raise ValueError('Не найден файл среза '+name)
        if digest(path) != manifest[name]:
            raise ValueError('Изменился файл среза '+name)
    return state


@contextmanager
def publishing(home, folder):
    """Never silently select an older run after failure or interruption."""
    import fcntl
    with (home/'capture.lock').open('a') as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise ValueError('Сбор уже выполняется в другом терминале') from None
        pointer = dict(folder=folder.name, status='running')
        save(home, 'last_capture', pointer)
        try:
            yield
            verify(folder, capture=True, include_reports=True)
            pointer.update(status='complete', manifest_sha256=digest(folder/'manifest.json'))
            save(home, 'last_capture', pointer)
        except BaseException:
            save(home, 'last_capture', dict(folder=folder.name, status='failed'))
            raise


def latest(home):
    home = home.resolve()
    if not (home/'last_capture.json').is_file():
        raise ValueError('Нет подготовленного среза. При доступе к Trino выполните sh run.sh capture')
    item = read(home, 'last_capture')
    if item.get('status') != 'complete':
        raise ValueError('Последний сбор не завершён. Старый срез автоматически не используется.')
    folder = home/item['folder']
    if folder.name != item['folder'] or folder.is_symlink() or folder.resolve().parent != home:
        raise ValueError('Некорректный путь к срезу')
    if digest(folder/'manifest.json') != item['manifest_sha256']:
        raise ValueError('Контрольная сумма списка файлов не совпадает')
    return folder
