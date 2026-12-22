"""Проверка размерных полей Uzum · только чтение."""
import argparse
from contextlib import nullcontext
from datetime import datetime, timezone
from importlib.util import find_spec
import os
from pathlib import Path
import sys

from . import __version__, collect, demo, queries, handoff
from .report import report, RULESET
from .scan import scan, read
from .rules import BROAD
from .repeat_rule import TARGET


def doctor():
    if len(queries.CODES)!=len(queries.FIELDS) or not Path(__file__).with_name('dashboard.html').exists():
        raise ValueError('Неполная поставка')
    print(f'Uzum Size Validation {__version__} · Python {sys.version.split()[0]}')
    print(f'Полей {len(queries.CODES)}, границ {len(BROAD)}, мерок для повторов {len(TARGET)}')
    print('Драйвер Trino', 'найден' if find_spec('trino') else 'потребуется для capture и live')
    home = Path(os.getenv('SIZE_VALIDATION_HOME','~/.uzum-size-validation')).expanduser()
    configured = all(os.getenv(k) for k in ('TRINO_HOST','TRINO_USER')) or (home/'connection.json').is_file()
    print('Параметры DWH', 'заданы' if configured else 'не заданы')
    print('Сетевые запросы не выполнялись.')


def manifest(folder):
    result = {}
    for path in sorted(folder.iterdir()):
        if path.is_file() and path.name not in {'manifest.json','state.json'}:
            result[path.name] = handoff.digest(path)
    return result


def run(args):
    home = args.work_dir.expanduser().resolve()
    package = Path(__file__).resolve().parent
    if (package.parents[1]/'pyproject.toml').exists() and home.is_relative_to(package.parents[1]):
        raise ValueError('Выберите рабочую папку вне репозитория')
    home.mkdir(parents=True,exist_ok=True,mode=0o700)
    if args.mode=='setup':
        return handoff.configure(home)
    out = home/datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S_%fZ')
    out.mkdir(mode=0o700)
    print(out,flush=True)
    state = dict(mode=args.mode,status='running',version=__version__,ruleset=RULESET)
    collect.save(out,'state',state)
    capture = args.mode == 'capture'
    try:
        with handoff.publishing(home, out) if capture else nullcontext():
            source = out
            is_demo = args.mode == 'demo'
            if capture or args.mode == 'live':
                if capture:
                    print('1/3 · Сбор данных. Сохраняйте подключение к Trino.',flush=True)
                    handoff.settings(home)
                collect.collect(out)
            elif is_demo:
                demo.create(out)
            else:
                local = args.mode == 'offline'
                source = handoff.latest(home) if local else args.source.expanduser().resolve()
                original = handoff.verify(source, capture=local)
                is_demo = original.get('demo',False)
                state['source_folder'] = source.name
                print('Локальный срез',source,flush=True)
                print('Время данных',read(source,'snapshots')['eav']['committed_at'],flush=True)
            data = scan(source)
            if capture or args.mode == 'live':
                if capture:
                    print('2/3 · Проверка авторства и таблиц продавцов. Trino ещё нужен.',flush=True)
                collect.evidence(out,data['why'])
            if capture:
                print('3/3 · Сохранение отчёта и проверка комплекта.',flush=True)
            summary = report(out,source,data,args.checks,args.previous,is_demo)
            collect.save(out,'manifest',manifest(out))
            state.update(status='complete',demo=is_demo,loading_approved=False,offline_ready=capture)
            collect.save(out,'state',state)
        print(f"Карточек с сигналами {summary['signals']['total']}. "
              f"Предложены изменения на {summary['recommendation_cards']['total']} карточках.")
        print(out/'report.html')
        if capture:
            print('Срез готов. Можно переключить VPN. Trino больше не нужен.',flush=True)
            print('Для локального пересчёта в этой же папке проекта выполните sh run.sh offline')
        return out
    except BaseException as exc:
        state.update(status='failed',offline_ready=False,error=type(exc).__name__)
        collect.save(out,'state',state)
        raise


def main():
    os.umask(0o077)
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest='mode',required=True)
    commands.add_parser('doctor',help='проверить комплект без сети')
    setup = commands.add_parser('setup',help='один раз сохранить параметры Trino без пароля')
    setup.add_argument('--work-dir',type=Path,default=os.getenv('SIZE_VALIDATION_HOME','~/.uzum-size-validation'))
    for mode,help_text in [('capture','одной командой собрать срез и отчёт для автономной работы'),
                           ('offline','повторить расчёт последнего capture без сети'),
                           ('demo','учебный пример без сети'),('live','свежие снимки Trino'),
                           ('replay','пересчитать завершённый срез без сети')]:
        cmd=commands.add_parser(mode,help=help_text)
        if mode=='replay':
            cmd.add_argument('source',type=Path,help='папка исходного среза')
        cmd.add_argument('--work-dir',type=Path,default=os.getenv('SIZE_VALIDATION_HOME','~/.uzum-size-validation'))
        if mode=='capture':
            cmd.set_defaults(previous=None,checks=None)
        else:
            cmd.add_argument('--previous',type=Path,help='предыдущий отчёт по тем же правилам')
            cmd.add_argument('--checks',type=Path,help='CSV с подтверждёнными решениями')
    args=parser.parse_args()
    try:
        if args.mode=='doctor':
            doctor()
        else:
            run(args)
    except ModuleNotFoundError as exc:
        if exc.name=='trino':
            parser.exit(1,'Для сбора нужен драйвер Trino. Установите его заранее через sh install.sh --install.\n')
        parser.exit(1,f'{exc}\n')
    except (ValueError,FileNotFoundError) as exc:
        parser.exit(1, f'{exc}\n')
    except Exception as exc:
        if args.mode in {'offline','replay','demo'}:
            parser.exit(1,f'{type(exc).__name__}. Проверьте папку среза и свободное место.\n')
        parser.exit(1,f'{type(exc).__name__}. Сбор прерван. Проверьте сеть, вход в Trino и права на чтение.\n')


if __name__=='__main__':
    main()
