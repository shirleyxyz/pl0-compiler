"""
PL/0（PASCAL 子集）语义分析 + 中间代码生成（三元式 / Triple）
- 一趟编译风格：递归下降语法分析过程中采用语法制导翻译（翻译模式），同步完成：
  1) 语义检查（至少：类型检查、声明/作用域检查、过程调用参数个数检查等）
  2) 三元式中间代码生成（op, arg1, arg2；结果隐含为三元式序号）
  3) 回填技术（Backpatching）：if / while 的条件跳转回填；并支持过程前向调用回填
  4) 构建数据流图（DFG：def-use 边），并提供 CFG（便于到达定义分析）

IR 约定：
- 变量/形参：使用“带词法层号的限定名”表示，如 "x@L1"，用于区分同名遮蔽
- 常量：直接使用 Python int
- 临时结果：三元式本身的序号，通过 Ref(idx) 引用，打印时显示为 "(idx)"
- 跳转目标：存放在跳转三元式的 arg2 字段中，为目标三元式序号（int）

三元式 op（算术/赋值用数学符号；其余保持英文便于区分）：
- 算术：+, -, ×, ÷（一元负号用 '-' 且 arg2 为 None）
- 赋值：=（arg1=左值变量名，arg2=右值）
- I/O：READ, WRITE
- 过程：PARAM, CALL, PROC_BEGIN, PROC_END
- 跳转：JMP, J<, J<=, J>, J>=, J=, J<>, JODD
"""

from __future__ import annotations
from dataclasses import dataclass, field
from typing import Any, Dict, Iterable, List, Optional, Set, Tuple, Union
from lexical_analysis import LexicalAnalyzer, Token
from pl0_frontend_onepass import SymbolKind, SymbolEntry, SymbolTable


# 错误结构
@dataclass
class CompileError:
    line: int
    column: int
    token_value: str
    message: str

    def __str__(self) -> str:
        if self.line == 0 and self.column == 0:
            location = "文件末尾"
        else:
            location = f"第{self.line}行, 第{self.column}列"
        return f"{location}: {self.message} (当前词素: '{self.token_value}')"


# 简单类型系统（PL/0 子集）
class ValueType:
    INT = "int"
    BOOL = "bool"
    PROC = "proc"
    ERROR = "error"


# 三元式（Triple）
@dataclass(frozen=True)
class Ref:
    """引用某条三元式的结果（其结果就是该三元式的序号）"""
    idx: int


Operand = Union[int, str, Ref, Tuple[Any, Any], Tuple[int, Optional[int]], None]


@dataclass
class Triple:
    op: str
    arg1: Operand = None
    arg2: Operand = None
    comment: str = ""  # 中文注释

    def __str__(self) -> str:
        return format_one_triple(self)


class TripleBuilder:
    def __init__(self) -> None:
        self.triples: List[Triple] = []

    def next_triple(self) -> int:
        return len(self.triples)

    def emit(self, op: str, arg1: Operand = None, arg2: Operand = None, comment: str = "") -> int:
        self.triples.append(Triple(op, arg1, arg2, comment))
        return len(self.triples) - 1

    def backpatch(self, addrs: Iterable[int], target: int) -> None:
        """将跳转三元式的 arg2 回填为 target"""
        for i in addrs:
            if 0 <= i < len(self.triples):
                self.triples[i].arg2 = target

    def patch_one(self, addr: int, target: int) -> None:
        self.backpatch([addr], target)


def format_operand(x: Operand) -> str:
    if x is None:
        return "_"
    if isinstance(x, Ref):
        return f"({x.idx})"
    if isinstance(x, tuple):
        # (left, right) / (argc, target)
        if len(x) == 2 and isinstance(x[0], int) and (x[1] is None or isinstance(x[1], int)):
            # (argc, target)
            argc, target = x
            t = "_" if target is None else str(target)
            return f"{argc}@{t}"
        # (left, right)
        return f"{format_operand(x[0])}, {format_operand(x[1])}"
    return str(x)


def format_one_triple(t: Triple, index: Optional[int] = None) -> str:
    cmt = f"  ; {t.comment}" if t.comment else ""
    head = f"({index}) " if index is not None else ""
    return f"{head}({t.op:6s}, {format_operand(t.arg1):>10s}, {format_operand(t.arg2):>10s}){cmt}"


def format_triple_listing(triples: List[Triple]) -> str:
    lines: List[str] = []
    for i, t in enumerate(triples):
        lines.append(format_one_triple(t, i))
    return "\n".join(lines)



# CFG / DFG
@dataclass
class BasicBlock:
    bid: int
    start: int
    end: int  # inclusive
    succ: Set[int] = field(default_factory=set)
    pred: Set[int] = field(default_factory=set)

    def __str__(self) -> str:
        return f"B{self.bid}[{self.start}..{self.end}]"


@dataclass
class ControlFlowGraph:
    blocks: List[BasicBlock]
    leader_to_bid: Dict[int, int]

    def to_dot(self) -> str:
        lines = ["digraph CFG {", '  node [shape=box];']
        for b in self.blocks:
            label = f"B{b.bid}\\n{b.start}..{b.end}"
            lines.append(f'  B{b.bid} [label="{label}"];')
        for b in self.blocks:
            for s in sorted(b.succ):
                lines.append(f"  B{b.bid} -> B{s};")
        lines.append("}")
        return "\n".join(lines)


@dataclass
class DataFlowGraph:
    # def-use 边：def_idx -> use_idx
    def_use_edges: Set[Tuple[int, int]] = field(default_factory=set)

    def to_dot(self) -> str:
        lines = ["digraph DFG {", '  node [shape=circle];']
        for d, u in sorted(self.def_use_edges):
            lines.append(f"  n{d} -> n{u};")
        lines.append("}")
        return "\n".join(lines)


JUMP_OPS = {"JMP", "JODD", "J<", "J<=", "J>", "J>=", "J=", "J<>"}


def build_cfg_triples(triples: List[Triple]) -> ControlFlowGraph:
    if not triples:
        return ControlFlowGraph(blocks=[], leader_to_bid={})

    leaders: Set[int] = {0}

    # 过程入口也视为 leader（便于图构建）
    for i, t in enumerate(triples):
        if t.op == "PROC_BEGIN":
            leaders.add(i)

    # 跳转目标与跳转后继
    for i, t in enumerate(triples):
        if t.op in JUMP_OPS:
            if isinstance(t.arg2, int) and 0 <= t.arg2 < len(triples):
                leaders.add(t.arg2)
            if i + 1 < len(triples):
                leaders.add(i + 1)

    sorted_leaders = sorted(leaders)
    blocks: List[BasicBlock] = []
    leader_to_bid: Dict[int, int] = {}

    for bid, start in enumerate(sorted_leaders):
        end = (sorted_leaders[bid + 1] - 1) if bid + 1 < len(sorted_leaders) else len(triples) - 1
        b = BasicBlock(bid=bid, start=start, end=end)
        blocks.append(b)
        leader_to_bid[start] = bid

    def block_of(pc: int) -> int:
        # 线性扫描足够用于课程设计规模
        for b in blocks:
            if b.start <= pc <= b.end:
                return b.bid
        return 0

    for b in blocks:
        last = triples[b.end]
        if last.op == "JMP":
            if isinstance(last.arg2, int):
                b.succ.add(block_of(last.arg2))
        elif last.op in {"JODD", "J<", "J<=", "J>", "J>=", "J=", "J<>"}:
            if isinstance(last.arg2, int):
                b.succ.add(block_of(last.arg2))
            if b.end + 1 < len(triples):
                b.succ.add(block_of(b.end + 1))
        elif last.op == "PROC_END":
            # 过程结束：不自动连到下一个过程（把过程之间当作独立子图）
            pass
        else:
            if b.end + 1 < len(triples):
                b.succ.add(block_of(b.end + 1))

    for b in blocks:
        for s in b.succ:
            blocks[s].pred.add(b.bid)

    return ControlFlowGraph(blocks=blocks, leader_to_bid=leader_to_bid)


def build_dfg_triples(triples: List[Triple], cfg: ControlFlowGraph) -> DataFlowGraph:
    """
    构建 def-use DFG：
    - 临时结果：若某条三元式使用了 Ref(k)，则必然有 def-use 边 k -> i
    - 变量：用到达定义（reaching definitions）分析，找出每个 use 可能对应的 def
    """
    dfg = DataFlowGraph()

    def is_var(x: Operand) -> bool:
        return isinstance(x, str) and x != ""

    def defs_var(i: int, t: Triple) -> Optional[str]:
        # 产生“变量定义”的三元式：赋值 / READ
        if t.op == "=":
            return t.arg1 if is_var(t.arg1) else None
        if t.op == "READ":
            return t.arg1 if is_var(t.arg1) else None
        return None

    def uses_vars(t: Triple) -> List[str]:
        u: List[str] = []
        if t.op == "=":
            if is_var(t.arg2):
                u.append(t.arg2)
        elif t.op == "WRITE":
            if is_var(t.arg1):
                u.append(t.arg1)
        elif t.op == "PARAM":
            if is_var(t.arg1):
                u.append(t.arg1)
        elif t.op in {"+", "-", "×", "÷"}:
            # 一元 '-'：arg2 为 None
            if is_var(t.arg1):
                u.append(t.arg1)
            if is_var(t.arg2):
                u.append(t.arg2)
        elif t.op == "JODD":
            if is_var(t.arg1):
                u.append(t.arg1)
        elif t.op in {"J<", "J<=", "J>", "J>=", "J=", "J<>"}:
            if isinstance(t.arg1, tuple) and len(t.arg1) == 2:
                a, b = t.arg1
                if is_var(a):
                    u.append(a)
                if is_var(b):
                    u.append(b)
        return u

    def uses_refs(t: Triple) -> List[int]:
        refs: List[int] = []
        def collect(x: Operand) -> None:
            if isinstance(x, Ref):
                refs.append(x.idx)
            elif isinstance(x, tuple):
                for it in x:
                    collect(it)  # type: ignore[arg-type]
        collect(t.arg1)
        collect(t.arg2)
        return refs

    # 预处理：每条三元式对变量的定义
    var_def_of: Dict[int, str] = {}
    all_var_defs: Dict[str, Set[int]] = {}
    for i, t in enumerate(triples):
        v = defs_var(i, t)
        if v is not None:
            var_def_of[i] = v
            all_var_defs.setdefault(v, set()).add(i)

    # 基本块内 gen/kill
    gen: List[Set[int]] = [set() for _ in cfg.blocks]
    kill: List[Set[int]] = [set() for _ in cfg.blocks]

    # 每个块最后一次对某变量的定义作为 gen（经典 reaching-def 处理）
    for b in cfg.blocks:
        last_def: Dict[str, int] = {}
        for i in range(b.start, b.end + 1):
            if i in var_def_of:
                last_def[var_def_of[i]] = i
        gen[b.bid] = set(last_def.values())
        # kill：该块定义的变量 v 的其他定义都被杀死
        k: Set[int] = set()
        for v in last_def.keys():
            k |= (all_var_defs.get(v, set()) - {last_def[v]})
        kill[b.bid] = k

    # 迭代求 in/out
    in_set: List[Set[int]] = [set() for _ in cfg.blocks]
    out_set: List[Set[int]] = [set() for _ in cfg.blocks]

    changed = True
    while changed:
        changed = False
        for b in cfg.blocks:
            new_in: Set[int] = set()
            for p in b.pred:
                new_in |= out_set[p]
            new_out = gen[b.bid] | (new_in - kill[b.bid])
            if new_in != in_set[b.bid] or new_out != out_set[b.bid]:
                in_set[b.bid] = new_in
                out_set[b.bid] = new_out
                changed = True

    # 用 reaching defs 建立 def-use 边 + Ref 直接边
    for b in cfg.blocks:
        # 将 in_set 变成 var -> defs 映射
        reaching: Dict[str, Set[int]] = {}
        for d in in_set[b.bid]:
            v = var_def_of.get(d)
            if v is not None:
                reaching.setdefault(v, set()).add(d)

        for i in range(b.start, b.end + 1):
            t = triples[i]

            # Ref(k) -> i
            for k in uses_refs(t):
                if 0 <= k < len(triples):
                    dfg.def_use_edges.add((k, i))

            # 变量 use：把可能到达的 def 都连过去
            for v in uses_vars(t):
                for d in reaching.get(v, set()):
                    dfg.def_use_edges.add((d, i))

            # 更新 reaching（块内逐条推进）
            dv = defs_var(i, t)
            if dv is not None:
                reaching[dv] = {i}

    return dfg

# 布尔回填记录
@dataclass
class BoolPatch:
    truelist: List[int] = field(default_factory=list)
    falselist: List[int] = field(default_factory=list)

# 一趟语义 + 三元式生成器（递归下降 + 翻译模式）
class PL0SemanticTripleGen:
    def __init__(self, tokens: List[Token], symbol_table: SymbolTable) -> None:
        self.tokens = tokens
        self.pos = 0
        self.tok: Optional[Token] = tokens[0] if tokens else None

        self.symtab = symbol_table
        self.tb = TripleBuilder()
        self.errors: List[CompileError] = []

        self.proc_stack: List[str] = []

    def advance(self) -> None:
        self.pos += 1
        self.tok = self.tokens[self.pos] if self.pos < len(self.tokens) else None

    def match(self, token_code: str) -> bool:
        if self.tok and self.tok.token_code == token_code:
            self.advance()
            return True
        return False

    def expect(self, token_code: str, message: str) -> Optional[Token]:
        if self.tok and self.tok.token_code == token_code:
            t = self.tok
            self.advance()
            return t
        self.error(message)
        return None

    def error(self, message: str, token: Optional[Token] = None) -> None:
        t = token or self.tok
        if t:
            self.errors.append(CompileError(t.line, t.column, t.value, message))
        else:
            self.errors.append(CompileError(0, 0, "EOF", message))

    def sync_to(self, follow: Set[str]) -> None:
        while self.tok and self.tok.token_code not in follow:
            self.advance()

    #  符号表辅助
    def lookup(self, name: str) -> Optional[SymbolEntry]:
        return self.symtab.lookup(name)

    def require_symbol(self, name: str, token: Optional[Token]) -> Optional[SymbolEntry]:
        e = self.lookup(name)
        if not e:
            self.error(f"未声明的标识符: {name}", token)
        return e

    def set_type(self, entry: SymbolEntry, ty: str) -> None:
        # SymbolEntry 默认没有 type 字段，这里动态挂接（满足“类型检查/更新符号表”）
        setattr(entry, "type", ty)

    def get_type(self, entry: Optional[SymbolEntry]) -> str:
        if entry is None:
            return ValueType.ERROR
        return getattr(entry, "type", ValueType.INT if entry.kind != SymbolKind.PROC else ValueType.PROC)

    def qualify(self, entry: SymbolEntry) -> str:
        """生成带词法层号的名字，用于区分同名遮蔽，便于数据流分析。"""
        return f"{entry.name}@L{entry.level}"

    def finalize_scope_layout(self, param_count: int) -> None:
        """
        重写当前作用域的 addr，使其更接近“运行栈活动记录布局”，便于后续扩展目标代码生成。
        约定：
          base+0 : 静态链 SL
          base+1 : 动态链 DL
          base+2 : 返回地址 RA
          base+3.. : 局部变量
          base-1.. : 形参（调用前压栈）
        形参：addr = i - param_count   (i: 0..p-1) -> -p..-1
        变量：addr = 3 + j             (j: 0..local_count-1)
        """
        scope = self.symtab.scopes[-1]
        params = sorted(
            [e for e in scope.values() if e.kind == SymbolKind.PARAM],
            key=lambda x: (x.addr if x.addr is not None else 10**9),
        )
        vars_ = sorted(
            [e for e in scope.values() if e.kind == SymbolKind.VAR],
            key=lambda x: (x.addr if x.addr is not None else 10**9),
        )

        for i, e in enumerate(params):
            e.addr = i - param_count
        for j, e in enumerate(vars_):
            e.addr = 3 + j

    #  对外接口
    def compile(self) -> Tuple[List[Triple], SymbolTable, List[CompileError], ControlFlowGraph, DataFlowGraph]:
        self.prog()
        if self.tok and self.tok.token_code != "EOF":
            self.error("程序结束后有多余内容")

        cfg = build_cfg_triples(self.tb.triples)
        dfg = build_dfg_triples(self.tb.triples, cfg)
        return self.tb.triples, self.symtab, self.errors, cfg, dfg


    # Grammar + 语义动作（翻译模式）
    def prog(self) -> None:
        # <prog> → program <id> ; <block> .
        self.expect("PROGRAM", "程序应以 'program' 关键字开始")
        name_tok = self.expect("ID", "程序名应为标识符")
        prog_name = name_tok.value if name_tok else "<anon>"

        if name_tok:
            e = self.symtab.define_proc(prog_name, params=[], token=name_tok)
            self.set_type(e, ValueType.PROC)

        self.expect("SEMICOLON", "程序名后应跟分号 ';'")

        self.proc_stack.append(prog_name)
        self.block(proc_name=prog_name, param_count=0, is_main=True)
        self.proc_stack.pop()

        if not self.match("PERIOD"):
            self.error("程序应以句号 '.' 结束")
            self.sync_to({"PERIOD", "EOF"})
            if self.tok and self.tok.token_code == "PERIOD":
                self.advance()

    def block(self, *, proc_name: str, param_count: int, is_main: bool) -> None:
        """
        <block> → [<condecl>][<vardecl>][<proc>]<body>
        """
        proc_entry = self.symtab.lookup(proc_name)
        if proc_entry and proc_entry.kind == SymbolKind.PROC:
            if proc_entry.addr is None:
                proc_entry.addr = self.tb.next_triple()  # 过程入口序号
                # 回填前向调用（同层互相调用）
                patches = getattr(proc_entry, "_call_patches", None)
                if patches:
                    for call_i in patches:
                        t = self.tb.triples[call_i]
                        # arg2 形如 (argc, target)
                        if isinstance(t.arg2, tuple) and len(t.arg2) == 2 and isinstance(t.arg2[0], int):
                            argc = t.arg2[0]
                            t.arg2 = (argc, proc_entry.addr)
                    proc_entry._call_patches = []
            self.set_type(proc_entry, ValueType.PROC)

        self.tb.emit("PROC_BEGIN", proc_name, None, comment=f"进入过程 {proc_name}")

        if self.tok and self.tok.token_code == "CONST":
            self.condecl()
        if self.tok and self.tok.token_code == "VAR":
            self.vardecl()

        # 更新当前作用域地址布局
        self.finalize_scope_layout(param_count=param_count)

        # 嵌套过程
        if self.tok and self.tok.token_code == "PROCEDURE":
            self.proc()
            while self.tok and self.tok.token_code == "SEMICOLON":
                self.advance()
                if self.tok and self.tok.token_code == "PROCEDURE":
                    self.proc()
                else:
                    break

        self.body()
        self.tb.emit("PROC_END", proc_name, None, comment=f"退出过程 {proc_name}")

    def condecl(self) -> None:
        # <condecl> → const <const> {, <const>} ;
        self.expect("CONST", "常量声明应以 'const' 关键字开始")
        self.const_def()
        while self.tok and self.tok.token_code == "COMMA":
            self.advance()
            self.const_def()
        if not self.match("SEMICOLON"):
            self.error("常量声明后应跟分号 ';'")
            self.sync_to({"VAR", "PROCEDURE", "BEGIN", "EOF"})

    def const_def(self) -> None:
        # <const> → <id> := <integer>
        id_tok = self.expect("ID", "常量名应为标识符")
        if not id_tok:
            self.sync_to({"ASSIGN", "COMMA", "SEMICOLON", "VAR", "PROCEDURE", "BEGIN", "EOF"})
            return
        if not self.match("ASSIGN"):
            self.error("常量定义应使用 ':=' 运算符")
            self.sync_to({"NUM", "COMMA", "SEMICOLON", "VAR", "PROCEDURE", "BEGIN", "EOF"})
            return
        num_tok = self.expect("NUM", "常量值应为整数")
        val: Optional[int] = None
        if num_tok:
            try:
                val = int(num_tok.value)
            except Exception:
                self.error("常量值不是合法整数", num_tok)
        e = self.symtab.define_const(id_tok.value, val, id_tok)
        self.set_type(e, ValueType.INT)

    def vardecl(self) -> None:
        # <vardecl> → var <id>{,<id>} ;
        self.expect("VAR", "变量声明应以 'var' 关键字开始")
        first = self.expect("ID", "变量名应为标识符")
        if not first:
            self.sync_to({"COMMA", "SEMICOLON", "PROCEDURE", "BEGIN", "EOF"})
            return
        e1 = self.symtab.define_var(first.value, first)
        self.set_type(e1, ValueType.INT)

        while self.tok and self.tok.token_code == "COMMA":
            self.advance()
            t = self.expect("ID", "变量名应为标识符")
            if not t:
                self.sync_to({"COMMA", "SEMICOLON", "EOF"})
                break
            e = self.symtab.define_var(t.value, t)
            self.set_type(e, ValueType.INT)

        if not self.match("SEMICOLON"):
            self.error("变量声明后应跟分号 ';'")
            self.sync_to({"PROCEDURE", "BEGIN", "EOF"})

    def proc(self) -> None:
        # procedure <id> ( [<id>{,<id>}] ) ; <block>
        self.expect("PROCEDURE", "过程声明应以 'procedure' 关键字开始")
        name_tok = self.expect("ID", "过程名应为标识符")
        if not name_tok:
            self.sync_to({"SEMICOLON", "CONST", "VAR", "PROCEDURE", "BEGIN", "EOF"})
            return

        proc_name = name_tok.value
        params: List[str] = []

        if self.tok and self.tok.token_code == "LPAREN":
            self.advance()
            if self.tok and self.tok.token_code != "RPAREN":
                p = self.expect("ID", "过程形参应为标识符")
                if p:
                    params.append(p.value)
                while self.tok and self.tok.token_code == "COMMA":
                    self.advance()
                    p2 = self.expect("ID", "过程形参应为标识符")
                    if p2:
                        params.append(p2.value)
                    else:
                        self.sync_to({"COMMA", "RPAREN", "SEMICOLON", "EOF"})
                        break
            if not self.match("RPAREN"):
                self.error("过程形参表应以右括号 ')' 结束")
                self.sync_to({"SEMICOLON", "CONST", "VAR", "PROCEDURE", "BEGIN", "EOF"})

        pe = self.symtab.define_proc(proc_name, params=params, token=name_tok)
        self.set_type(pe, ValueType.PROC)

        if not self.match("SEMICOLON"):
            self.error("过程名后应跟分号 ';'")
            self.sync_to({"CONST", "VAR", "PROCEDURE", "BEGIN", "EOF"})

        # 进入过程作用域
        self.symtab.enter_scope()
        self.proc_stack.append(proc_name)

        # 定义形参（临时地址，后续 finalize_scope_layout 会重写）
        for pn in params:
            p_entry = self.symtab.define_param(pn, token=None)
            self.set_type(p_entry, ValueType.INT)

        self.block(proc_name=proc_name, param_count=len(params), is_main=False)

        self.proc_stack.pop()
        self.symtab.exit_scope()

    def body(self) -> None:
        # begin <statement> { ; <statement> } end
        self.expect("BEGIN", "复合语句应以 'begin' 关键字开始")

        self.statement()

        stmt_start = {"ID", "IF", "WHILE", "CALL", "READ", "WRITE", "BEGIN"}
        while self.tok:
            if self.tok.token_code == "SEMICOLON":
                self.advance()
                if self.tok and self.tok.token_code == "END":
                    break
                self.statement()
                continue

            if self.tok.token_code in stmt_start:
                self.error("语句之间缺少分号 ';'")
                self.statement()
                continue
            break

        self.expect("END", "复合语句应以 'end' 关键字结束")

    def statement(self) -> None:
        if not self.tok:
            self.error("期望语句但到达文件末尾")
            return

        tk = self.tok.token_code

        # 赋值：<id> := <exp>
        if tk == "ID":
            id_tok = self.tok
            self.advance()

            target = self.require_symbol(id_tok.value, id_tok)
            if target and target.kind == SymbolKind.CONST:
                self.error("常量不能被赋值", id_tok)
            if target and target.kind == SymbolKind.PROC:
                self.error("过程名不能出现在赋值左值位置", id_tok)

            if not self.match("ASSIGN"):
                self.error("赋值语句应使用 ':=' 运算符")
                self.sync_to({"ID", "NUM", "LPAREN", "PLUS", "MINUS",
                              "SEMICOLON", "END", "ELSE", "DO", "THEN", "EOF"})
                return

            rhs, ty = self.exp()
            if ty != ValueType.INT and ty != ValueType.ERROR:
                self.error("赋值右侧应为整数表达式", id_tok)

            if target and target.kind in {SymbolKind.VAR, SymbolKind.PARAM}:
                self.tb.emit("=", self.qualify(target), rhs, comment=f"{target.name} 赋值")
            return

        # if <lexp> then <statement> [else <statement>]
        if tk == "IF":
            if_tok = self.tok
            self.advance()

            bp = self.lexp()
            if bp is None:
                self.sync_to_statement_start()
                return

            if not self.match("THEN"):
                self.error("if语句的条件后应跟 'then' 关键字")
                self.sync_to_statement_start()
                return

            then_entry = self.tb.next_triple()
            self.tb.backpatch(bp.truelist, then_entry)
            self.statement()

            if self.tok and self.tok.token_code == "ELSE":
                jmp_over_else = self.tb.emit("JMP", None, None, comment="if：跳过 else（待回填）")
                else_entry = self.tb.next_triple()
                self.tb.backpatch(bp.falselist, else_entry)

                self.advance()  # consume ELSE
                self.statement()

                after_else = self.tb.next_triple()
                self.tb.patch_one(jmp_over_else, after_else)
            else:
                after_then = self.tb.next_triple()
                self.tb.backpatch(bp.falselist, after_then)
            return

        # while <lexp> do <statement>
        if tk == "WHILE":
            self.advance()
            loop_start = self.tb.next_triple()
            bp = self.lexp()
            if bp is None:
                self.sync_to_statement_start()
                return

            if not self.match("DO"):
                self.error("while语句的条件后应跟 'do' 关键字")
                self.sync_to_statement_start()
                return

            body_entry = self.tb.next_triple()
            self.tb.backpatch(bp.truelist, body_entry)
            self.statement()
            self.tb.emit("JMP", None, loop_start, comment="while：回到循环开始")

            loop_end = self.tb.next_triple()
            self.tb.backpatch(bp.falselist, loop_end)
            return

        # call <id> [ ( <exp> {, <exp>} ) ]
        if tk == "CALL":
            call_tok = self.tok
            self.advance()
            name_tok = self.expect("ID", "call语句后应跟过程名")

            proc_entry: Optional[SymbolEntry] = None
            if name_tok:
                proc_entry = self.require_symbol(name_tok.value, name_tok)
                if proc_entry and proc_entry.kind != SymbolKind.PROC:
                    self.error("call 的目标必须是过程", name_tok)
                    proc_entry = None

            actuals: List[Operand] = []
            if self.tok and self.tok.token_code == "LPAREN":
                self.advance()
                if self.tok and self.tok.token_code != "RPAREN":
                    p, ty = self.exp()
                    if ty != ValueType.INT and ty != ValueType.ERROR:
                        self.error("实参应为整数表达式", call_tok)
                    actuals.append(p)
                    while self.tok and self.tok.token_code == "COMMA":
                        self.advance()
                        p2, ty2 = self.exp()
                        if ty2 != ValueType.INT and ty2 != ValueType.ERROR:
                            self.error("实参应为整数表达式", call_tok)
                        actuals.append(p2)
                if not self.match("RPAREN"):
                    self.error("call语句实参表应以右括号 ')' 结束")
                    self.sync_to_statement_end()

            if proc_entry:
                formal_count = len(proc_entry.params)
                if len(actuals) != formal_count:
                    self.error(f"过程 '{proc_entry.name}' 形参个数为 {formal_count}，但实参个数为 {len(actuals)}", name_tok)

                for i, a in enumerate(actuals):
                    self.tb.emit("PARAM", a, i, comment=f"传入第{i}个实参")

                # CALL 的 arg2 存 (argc, target)；target 可能需要前向回填
                target = proc_entry.addr if proc_entry.addr is not None else None
                call_i = self.tb.emit("CALL", proc_entry.name, (len(actuals), target), comment=f"调用过程 {proc_entry.name}")

                if proc_entry.addr is None:
                    patches = getattr(proc_entry, "_call_patches", None)
                    if patches is None:
                        proc_entry._call_patches = [call_i]
                    else:
                        patches.append(call_i)
            return

        # read ( <id> {, <id>} )
        if tk == "READ":
            self.advance()
            self.expect("LPAREN", "read语句后应跟左括号 '('")
            t = self.expect("ID", "read语句中期望标识符")
            if t:
                self.emit_read_id(t)
            while self.tok and self.tok.token_code == "COMMA":
                self.advance()
                t2 = self.expect("ID", "read语句中期望标识符")
                if t2:
                    self.emit_read_id(t2)
                else:
                    self.sync_to({"COMMA", "RPAREN", "EOF"})
                    break
            if not self.match("RPAREN"):
                self.error("read语句后应跟右括号 ')'")
                self.sync_to_statement_end()
            return

        # write ( <exp> {, <exp>} )
        if tk == "WRITE":
            write_tok = self.tok
            self.advance()
            self.expect("LPAREN", "write语句后应跟左括号 '('")

            p, ty = self.exp()
            if ty != ValueType.INT and ty != ValueType.ERROR:
                self.error("write 只能输出整数表达式", write_tok)
            self.tb.emit("WRITE", p, None, comment="输出表达式")

            while self.tok and self.tok.token_code == "COMMA":
                self.advance()
                p2, ty2 = self.exp()
                if ty2 != ValueType.INT and ty2 != ValueType.ERROR:
                    self.error("write 只能输出整数表达式", write_tok)
                self.tb.emit("WRITE", p2, None, comment="输出表达式")

            if not self.match("RPAREN"):
                self.error("write语句后应跟右括号 ')'")
                self.sync_to_statement_end()
            return

        # 嵌套复合语句
        if tk == "BEGIN":
            self.body()
            return

        self.error(f"期望语句，但发现 '{self.tok.value}'")
        self.sync_to_statement_end()

    def emit_read_id(self, id_tok: Token) -> None:
        e = self.require_symbol(id_tok.value, id_tok)
        if not e:
            return
        if e.kind == SymbolKind.CONST:
            self.error("read 不能读入到常量", id_tok)
            return
        if e.kind == SymbolKind.PROC:
            self.error("read 不能读入到过程名", id_tok)
            return
        self.tb.emit("READ", self.qualify(e), None, comment=f"读入到 {e.name}")

    #  表达式 / 条件

    def lexp(self) -> Optional[BoolPatch]:
        """
        <lexp> → <exp> <lop> <exp> | odd <exp>
        关系表达式翻译模式（回填）：
          i = emit("J<op>", (E1.place, E2.place), _)
          j = emit("JMP", _, _)
          return truelist=[i], falselist=[j]

        odd E：
          i = emit("JODD", E.place, _)
          j = emit("JMP", _, _)
        """
        if self.tok and self.tok.token_code == "ODD":
            odd_tok = self.tok
            self.advance()
            p, ty = self.exp()
            if ty != ValueType.INT and ty != ValueType.ERROR:
                self.error("odd 的操作数应为整数表达式", odd_tok)
            i = self.tb.emit("JODD", p, None, comment="若为奇数则跳转（待回填）")
            j = self.tb.emit("JMP", None, None, comment="odd：否则跳转（待回填）")
            return BoolPatch(truelist=[i], falselist=[j])

        left_p, left_ty = self.exp()
        lop_tokens = {"EQ", "NE", "LT", "LE", "GT", "GE"}
        if not (self.tok and self.tok.token_code in lop_tokens):
            self.error("期望关系运算符 (=, <>, <, <=, >, >=)")
            self.sync_to({"ID", "NUM", "LPAREN", "PLUS", "MINUS", "THEN", "DO", "SEMICOLON", "END", "EOF"})
            return None

        op_tok = self.tok
        self.advance()
        right_p, right_ty = self.exp()

        if left_ty != ValueType.INT and left_ty != ValueType.ERROR:
            self.error("关系运算左操作数应为整数", op_tok)
        if right_ty != ValueType.INT and right_ty != ValueType.ERROR:
            self.error("关系运算右操作数应为整数", op_tok)

        rel_map = {
            "EQ": "J=",
            "NE": "J<>",
            "LT": "J<",
            "LE": "J<=",
            "GT": "J>",
            "GE": "J>=",
        }
        jtrue = self.tb.emit(rel_map[op_tok.token_code], (left_p, right_p), None, comment=f"若 {op_tok.value} 成立则跳转（待回填）")
        jfalse = self.tb.emit("JMP", None, None, comment="条件不成立跳转（待回填）")
        return BoolPatch(truelist=[jtrue], falselist=[jfalse])

    def exp(self) -> Tuple[Operand, str]:
        # <exp> → [+|-]<term>{(+|-)<term>}
        sign = None
        if self.tok and self.tok.token_code in {"PLUS", "MINUS"}:
            sign = self.tok.token_code
            self.advance()

        place, ty = self.term()

        if sign == "MINUS":
            if ty == ValueType.INT:
                i = self.tb.emit("-", place, None, comment="一元负号")
                place = Ref(i)
            elif ty != ValueType.ERROR:
                self.error("一元负号只能用于整数", self.tok)

        while self.tok and self.tok.token_code in {"PLUS", "MINUS"}:
            op = self.tok.token_code
            self.advance()
            r_place, r_ty = self.term()

            if ty != ValueType.INT and ty != ValueType.ERROR:
                ty = ValueType.ERROR
            if r_ty != ValueType.INT and r_ty != ValueType.ERROR:
                ty = ValueType.ERROR

            if ty == ValueType.INT:
                if op == "PLUS":
                    i = self.tb.emit("+", place, r_place, comment="加法")
                else:
                    i = self.tb.emit("-", place, r_place, comment="减法")
                place = Ref(i)
            else:
                # 出错后继续推进，避免崩溃
                i = self.tb.emit("+", place, r_place, comment="（错误恢复）")
                place = Ref(i)

        return place, (ValueType.INT if ty != ValueType.ERROR else ValueType.ERROR)

    def term(self) -> Tuple[Operand, str]:
        # <term> → <factor>{(*|/)<factor>}
        place, ty = self.factor()
        while self.tok and self.tok.token_code in {"MUL", "DIV"}:
            op = self.tok.token_code
            self.advance()
            r_place, r_ty = self.factor()

            if ty != ValueType.INT and ty != ValueType.ERROR:
                ty = ValueType.ERROR
            if r_ty != ValueType.INT and r_ty != ValueType.ERROR:
                ty = ValueType.ERROR

            if ty == ValueType.INT:
                if op == "MUL":
                    i = self.tb.emit("×", place, r_place, comment="乘法")
                else:
                    i = self.tb.emit("÷", place, r_place, comment="除法")
                place = Ref(i)
            else:
                i = self.tb.emit("×", place, r_place, comment="（错误恢复）")
                place = Ref(i)

        return place, (ValueType.INT if ty != ValueType.ERROR else ValueType.ERROR)

    def factor(self) -> Tuple[Operand, str]:
        # <factor> → <id> | <integer> | ( <exp> )
        if not self.tok:
            self.error("期望因子但到达文件末尾")
            return 0, ValueType.ERROR

        tk = self.tok.token_code

        if tk == "ID":
            t = self.tok
            self.advance()
            e = self.require_symbol(t.value, t)
            if not e:
                return 0, ValueType.ERROR

            if e.kind == SymbolKind.CONST:
                self.set_type(e, ValueType.INT)
                v = 0 if e.value is None else int(e.value)
                return v, ValueType.INT

            if e.kind in {SymbolKind.VAR, SymbolKind.PARAM}:
                self.set_type(e, ValueType.INT)
                return self.qualify(e), ValueType.INT

            if e.kind == SymbolKind.PROC:
                self.set_type(e, ValueType.PROC)
                self.error("过程名不能作为表达式因子", t)
                return 0, ValueType.ERROR

        if tk == "NUM":
            t = self.tok
            self.advance()
            try:
                v = int(t.value)
            except Exception:
                v = 0
                self.error("整数常量不合法", t)
            return v, ValueType.INT

        if tk == "LPAREN":
            self.advance()
            p, ty = self.exp()
            self.expect("RPAREN", "表达式后应跟右括号 ')'")
            return p, ty

        self.error(f"期望因子(标识符、整数或左括号)，但发现 '{self.tok.value}'")
        self.sync_to_factor_end()
        return 0, ValueType.ERROR

    # 错误恢复集合
    def sync_to_statement_end(self) -> None:
        self.sync_to({"SEMICOLON", "END", "ELSE", "DO", "THEN", "PERIOD", "EOF"})

    def sync_to_statement_start(self) -> None:
        self.sync_to({"ID", "IF", "WHILE", "CALL", "READ", "WRITE", "BEGIN", "EOF"})

    def sync_to_factor_end(self) -> None:
        self.sync_to({"MUL", "DIV", "PLUS", "MINUS", "SEMICOLON", "END", "RPAREN",
                      "COMMA", "EQ", "NE", "LT", "LE", "GT", "GE", "THEN", "DO", "PERIOD", "EOF"})



# 对外统一接口（供 main 调用）
def compile_triples_with_symtab(
    tokens: List[Token],
    symtab: SymbolTable,
):
    gen = PL0SemanticTripleGen(tokens, symtab)
    triples, symtab2, errors, cfg, dfg = gen.compile()
    return triples, symtab2, errors, cfg, dfg


def merge_updates_into(frontend_symtab: SymbolTable, local_symtab: SymbolTable) -> None:
    """
    将 local_symtab 中可用的信息回写到 frontend_symtab：
    - 对同名同 kind 的全局符号项：回写 addr / params
    - 对过程项：回写 addr（过程入口三元式序号）
    - 回写动态挂接的 type 属性（若存在）
    """
    # 只保证回写到 frontend_symtab 现存的 scope 项（通常是全局）
    for scope in frontend_symtab.scopes:
        for name, fe in scope.items():
            le = local_symtab.lookup(name)
            if le is None:
                continue
            # 基本字段回写
            fe.addr = le.addr
            fe.params = list(le.params)
            # type（若 local 上挂了）
            if hasattr(le, "type"):
                setattr(fe, "type", getattr(le, "type"))


__all__ = [
    "Ref",
    "Triple",
    "CompileError",
    "ControlFlowGraph",
    "DataFlowGraph",
    "compile_triples_onepass",
    "format_triple_listing",
]
