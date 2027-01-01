"""Local HTTP interface. Program uploads are data until the isolated policy runner validates them."""
import logging
from . import grasp_arena as game
from .agent_bridge import web as guard
from .free_http import _read_body
from .free_grasp import Problem, require
from .arena_runner import RunnerError, code_bytes

BASE="/api/grasp-arena"
LOG=logging.getLogger(__name__)


def validate(payload):
    require(type(payload) is dict)
    action=payload.get("action")
    if action in ("stop","publish"):
        require(set(payload)=={"action","id"} and type(payload["id"]) is str and game.RUN_ID.fullmatch(payload["id"]))
        return
    require(action in ("score","play","codex"))
    game.check_slug(payload.get("object"))
    if action in ("score","play"):
        try:code_bytes(payload.get("source"))
        except RunnerError as exc:raise Problem(exc.zh,exc.en) from None
    if action=="play":
        require(set(payload)=={"action","object","source","mu","x","y","mass"})
        for k,lo,hi in (("mu",.1,1.2),("mass",.5,2.),("x",-30,30),("y",-30,30)):
            value=payload[k]
            require(type(value) in (float,int) and lo<=value<=hi,
                    "请检查物体质量、摩擦和位置。","Check mass, friction and position.")
        return
    fields={"action","object","name","parent","all"}
    require(set(payload)==fields|({"source"} if action=="score" else {"consent"}))
    if action=="codex":require(payload["consent"]=="code-session")
    name=payload["name"]
    require(type(name) is str and 1<=len(name)<=32 and name.strip() and name.isprintable(),
            "请填入 1 至 32 个字的作品名。","Enter a title of 1 to 32 characters.")
    parent=payload["parent"]
    require(parent is None or type(parent) is str and game.WORK_ID.fullmatch(parent))
    require(type(payload["all"]) is bool)


def api(handler,path,qs):
    send=handler._send_json
    addr,headers=handler.client_address[0],handler.headers
    try:
        guard.reader(addr,headers)
        require(path in (BASE,BASE+"/motion",BASE+"/kit",BASE+"/share",BASE+"/coverage"),"页面不存在。","Page not found.",404)
        require(all(len(v)==1 for v in qs.values()))
        args={k:v[0] for k,v in qs.items()}
        mark=guard.mark_of(headers.get("Cookie"))
        extra={}
        if handler.command=="POST":
            require(path==BASE,"该文件只支持读取。","This file is read-only.",405)
            require(not args and headers.get_content_type()=="application/json")
            mark=guard.writer(addr,headers)
            payload=_read_body(handler)
            validate(payload)
            if payload["action"]=="play":
                out=game.play(payload)
            else:
                out=dict(job=game.start(mark,payload))
        else:
            require(handler.command=="GET")
            if path==BASE+"/coverage" or (path==BASE+"/motion" and "target" in args):
                require(set(args)=={"object","id","target"})
                work=game.read_work(args["object"],args["id"])
                if path==BASE+"/coverage":
                    return send(game.coverage_result(work,args["target"]))
                return handler._serve_file(game.coverage_motion(work,args["target"]))
            if path==BASE+"/motion":
                require(set(args) in ({"object","id"},{"object","id","robust"}) and args.get("robust","0") in ("0","1"))
                return handler._serve_file(game.motion(args["object"],args["id"],args.get("robust")=="1"))
            if path==BASE+"/share":
                require({"object","id"}<=set(args)<={"object","id","trial","robust","lang","target"})
                lang=args.get("lang","zh")
                require(lang in ("en","zh") and args.get("robust","0") in ("0","1"))
                n=args.get("trial","1")
                require(n.isascii() and n.isdigit() and 1<=len(n)<=2 and 1<=int(n)<=20)
                row=game.read_work(args["object"],args["id"])
                stress=args.get("robust")=="1"
                target=args.get("target")
                if target is not None:
                    game.check_slug(target)
                    require(not stress and int(n)<=len(game.TRANSFER))
                else:
                    require(int(n)<=len(row.get("robust_trials" if stress else "trials",[])))
                from . import arena_share
                data=arena_share.build(row,int(n),stress,lang,target=target)
                label="coverage" if target else "mass" if stress else "standard"
                file="grasp-{}-{}-{}.html".format(target or row["object"],label,int(n))
                handler.send_response(200)
                handler.send_header("Content-Type","text/html; charset=utf-8")
                handler.send_header("Content-Disposition",f'attachment; filename="{file}"')
                handler.send_header("X-Content-Type-Options","nosniff")
                handler.send_header("Content-Length",str(len(data)))
                handler.send_header("Cache-Control","no-store")
                handler.end_headers()
                return handler.wfile.write(data)
            if path==BASE+"/kit":
                require(set(args)=={"object"})
                from .arena_kit import kit
                return handler._serve_file(kit(args["object"]),download=True)
            if not mark:
                cookie=guard.new_mark()
                mark=cookie["mark"]
                extra={"Set-Cookie":cookie["header"]}
            if set(args)=={"job"}:
                out=dict(job=game.get_job(args["job"]))
            elif args=={"check":"1"}:
                out=game.probe(mark)
            else:
                require(set(args)<={"object","id"})
                out=game.state(args.get("object","ladle"),args.get("id"))
        return send(dict(out,token=guard.token(mark),header=guard.HEADER),headers=extra)
    except guard.Denied as exc:
        return send(dict(error="请通过本机挑战页操作。",error_en="Use the local challenge page."),status=exc.status)
    except Problem as exc:
        return send(dict(error=exc.zh,error_en=exc.en),status=exc.status)
    except (BrokenPipeError,ConnectionResetError):
        return
    except Exception:
        LOG.exception("Arena request failed")
        return send(dict(error="暂时无法打开挑战，请重试。",error_en="Challenge unavailable. Please retry."),status=500)
