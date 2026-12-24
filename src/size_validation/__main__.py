"""Проверка размерных полей Uzum · только чтение."""
import argparse
from datetime import datetime, timezone
import hashlib
from importlib.util import find_spec
import os
from pathlib import Path
import sys

from . import __version__, collect, demo, queries
from .report import report, RULESET
from .scan import scan, read
from .rules import BROAD
from .repeat_rule import TARGET


def doctor():
    if len(queries.CODES)!=len(queries.FIELDS) or not Path(__file__).with_name('dashboard.html').exists():
        raise ValueError('Неполная поставка')
    print(f'Uzum Size Validation {__version__} · Python {sys.version.split()[0]}')
    print(f'Полей {len(queries.CODES)}, границ {len(BROAD)}, мерок для повторов {len(TARGET)}')
    print('Драйвер Trino', 'найден' if find_spec('trino') else 'потребуется для live')
    print('Параметры DWH', 'заданы' if all(os.getenv(k) for k in ['TRINO_HOST','TRINO_USER']) else 'не заданы')
    print('Сетевые запросы не выполнялись.')


def manifest(folder):
    result = {}
    for path in sorted(folder.iterdir()):
        if path.is_file() and path.name not in {'manifest.json','state.json'}:
            with path.open('rb') as stream:
                result[path.name] = hashlib.file_digest(stream,'sha256').hexdigest()
    return result


def run(args):
    home = args.work_dir.expanduser().resolve()
    package = Path(__file__).resolve().parent
    if (package.parents[1]/'pyproject.toml').exists() and home.is_relative_to(package.parents[1]):
        raise ValueError('Выберите рабочую папку вне репозитория')
    home.mkdir(parents=True,exist_ok=True,mode=0o700)
    out = home/datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S_%fZ')
    out.mkdir(mode=0o700)
    print(out,flush=True)
    state = dict(mode=args.mode,status='running',version=__version__,ruleset=RULESET)
    collect.save(out,'state',state)
    source = out
    is_demo = args.mode=='demo'
    try:
        if args.mode=='live':
            collect.collect(out)
        elif is_demo:
            demo.create(out)
        else:
            source = args.source.resolve()
            original = read(source,'state')
            if original.get('ruleset')!=RULESET:
                raise ValueError('Для v13 нужен новый срез. При доступе к Trino выполните sh run.sh live')
            if original['status']!='complete' or not (source/'measure_pack.json').exists():
                raise ValueError('Укажите каталог завершённого исходного среза')
            if not original.get('live') and original.get('mode') not in ('demo','live'):
                raise ValueError('Нет подтверждения полноты журнала исходного среза')
            is_demo = original.get('demo',False)
            if (source/'manifest.json').exists():
                for file,digest in read(source,'manifest').items():
                    if Path(file).name!=file or not (source/file).is_file():
                        raise ValueError('Проверьте комплектность среза')
                    with (source/file).open('rb') as stream:
                        if hashlib.file_digest(stream,'sha256').hexdigest()!=digest:
                            raise ValueError('Изменился файл среза '+file)
        data = scan(source)
        if args.mode=='live':
            collect.evidence(out,data['why'])
        summary = report(out,source,data,args.checks,args.previous,is_demo)
        collect.save(out,'manifest',manifest(out))
        state.update(status='complete',demo=is_demo,loading_approved=False)
        collect.save(out,'state',state)
        print(f"Карточек с сигналами {summary['signals']['total']}. "
              f"Предложены изменения на {summary['recommendation_cards']['total']} карточках.")
        print(out/'report.html')
        return out
    except BaseException as exc:
        state.update(status='failed',error=type(exc).__name__)
        collect.save(out,'state',state)
        raise


def main():
    os.umask(0o077)
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest='mode',required=True)
    commands.add_parser('doctor',help='проверить комплект без сети')
    for mode,help_text in [('demo','учебный пример без сети'),('live','свежие снимки Trino'),
                           ('replay','пересчитать завершённый срез без сети')]:
        cmd=commands.add_parser(mode,help=help_text)
        if mode=='replay':
            cmd.add_argument('source',type=Path,help='папка исходного среза')
        cmd.add_argument('--work-dir',type=Path,default=os.getenv('SIZE_VALIDATION_HOME','~/.uzum-size-validation'))
        cmd.add_argument('--previous',type=Path,help='предыдущий отчёт по тем же правилам')
        cmd.add_argument('--checks',type=Path,help='CSV с подтверждёнными решениями')
    args=parser.parse_args()
    try:
        if args.mode=='doctor':
            doctor()
        else:
            run(args)
    except (ValueError,FileNotFoundError,ModuleNotFoundError) as exc:
        parser.exit(1,f'{exc}\n')
    except Exception as exc:
        parser.exit(1,f'{type(exc).__name__}. Расчёт прерван. Проверьте доступ к DWH и полноту данных.\n')


if __name__=='__main__':
    main()
