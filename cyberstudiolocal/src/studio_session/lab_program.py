"""Versionable numerical tools. Only finite scalar signals enter an expression.
We interpret the AST, never compile or run user Python in a training process.
"""
from __future__ import annotations

import ast
import math
import operator
import re
if __package__:
    from .lab_gait import SENSORS
else:
    from lab_gait import SENSORS

OPS = {ast.Add:operator.add,ast.Sub:operator.sub,ast.Mult:operator.mul,ast.Div:operator.truediv,
       ast.Lt:operator.lt,ast.LtE:operator.le,ast.Gt:operator.gt,ast.GtE:operator.ge,ast.Eq:operator.eq,
       ast.NotEq:operator.ne,ast.Mod:operator.mod}
FN = {"min":min, "max":max, "sqrt":math.sqrt, "sin":math.sin, "cos":math.cos,
      "exp":math.exp, "tanh":math.tanh, "abs":abs, "log":math.log, "clip":lambda x,l,h:min(h,max(x,l))}
FIELDS = ("phase", "time", "height", "upright", "balance", "tracking", "pose_error",
          "root_error","speed_error","left_error","right_error","effort","left_load","right_load",
          "nonhand_load","displacement","forward","back_load","tilt","stable","grip","trigger",
          "index_load","wick_distance","lights","on_table","object_error","bent","drift","foot_load","ref_frame")+SENSORS
EXTRA = ("q","dq","target","index","previous","frame")


def parse(text,available):
    tree=ast.parse(text,mode="eval")
    if sum(1 for _ in ast.walk(tree))>150:
        raise ValueError("单个表达式过长，请拆为多个具名信号")
    def build(n):
        if isinstance(n, ast.Constant) and type(n.value) in (float,int) and abs(n.value)<1e12:
            v=float(n.value)
            return lambda ctx:v
        if isinstance(n,ast.Name) and n.id in available:
            return lambda ctx:ctx[n.id]
        if isinstance(n,ast.UnaryOp) and type(n.op) in (ast.UAdd,ast.USub):
            f=build(n.operand)
            return lambda ctx:f(ctx) if type(n.op)==ast.UAdd else -f(ctx)
        if isinstance(n,ast.IfExp):
            a,b,c=map(build,(n.test,n.body,n.orelse))
            return lambda ctx:b(ctx) if a(ctx) else c(ctx)
        if isinstance(n,ast.Call) and isinstance(n.func,ast.Name) and n.func.id in FN and not n.keywords:
            f=FN[n.func.id]
            args=list(map(build,n.args))
            return lambda ctx:f(*(a(ctx) for a in args))
        if isinstance(n,ast.BinOp) and type(n.op) in OPS:
            op=OPS[type(n.op)]
            a,b=build(n.left),build(n.right)
            return lambda ctx:op(a(ctx),b(ctx))
        if isinstance(n,ast.Compare) and len(n.ops)==1 and type(n.ops[0]) in OPS:
            op=OPS[type(n.ops[0])]
            a,b=build(n.left),build(n.comparators[0])
            return lambda ctx:float(op(a(ctx),b(ctx)))
        raise ValueError("未定义的信号或不支持的语法 "+ast.unparse(n)[:80])
    return build(tree.body)


class Program:
    def __init__(self,source,inputs=FIELDS):
        self.lines=[]
        names=set(inputs)
        for st in ast.parse(source).body:
            if not isinstance(st,ast.Assign) or len(st.targets)!=1 or not isinstance(st.targets[0],ast.Name):
                raise ValueError("每行使用一个具名数值赋值")
            name=st.targets[0].id
            if not re.fullmatch("[a-z][a-z0-9_]{0,39}",name) or name in names or name in FN:
                raise ValueError("名称无效或重复 "+name)
            self.lines.append((name,parse(ast.unparse(st.value),names)))
            names.add(name)
        self.outputs=[n for n,_ in self.lines]

    def __call__(self,inputs):
        values=dict(inputs)
        for name,f in self.lines:
            x=float(f(values))
            if not math.isfinite(x):
                raise ValueError("工具输出非有限数 "+name)
            values[name]=x
        return {k:values[k] for k in self.outputs}

