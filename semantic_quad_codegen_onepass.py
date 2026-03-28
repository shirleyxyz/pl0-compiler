"""
PL/0（PASCAL 子集）语义分析 + 中间代码生成（四元式）
- 一趟编译风格：在递归下降分析过程中采用语法制导翻译（翻译模式）同步完成语义检查与四元式生成
- 复用并更新 pl0_frontend_onepass.py 中的 SymbolTable / SymbolEntry / SymbolKind
- 中间表示：四元式（op, arg1, arg2, res）
- 回填技术（Backpatching）
- 构建中间代码图：
  * CFG：控制流图（基本块 + 边）
  * DFG：数据流图（def-use 边；基于到达定义 reaching definitions）

IR 约定：
- 临时变量：形如 "t1@L2"（带词法层号 level）
- 标识符：形如 "x@L1"（带词法层号 level，用于区分同名遮蔽）
- 整数常量：直接使用 Python int
- 跳转目标：存放在跳转四元式的 res 字段中，为目标四元式序号（int）

支持的四元式 op（可按需要扩展）：
- 算术：ADD, SUB, MUL, DIV, NEG
- 赋值：ASSIGN
- I/O：READ, WRITE
- 过程：PARAM, CALL, PROC_BEGIN, PROC_END
- 跳转：JMP, J<, J<=, J>, J>=, J=, J<>（条件跳转语义统一为：if (arg1 rel arg2) goto res）
"""

from __future__ import annotations
from dataclasses import dataclass, field
from typing import Any, Dict, Iterable, List, Optional, Set, Tuple
from lexical_analysis import Token
from pl0_frontend_onepass import SymbolKind, SymbolEntry, SymbolTable



# 错误定义，用于“不断编译”式的错误收集与展示（便于前端汇总输出）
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

# 类型系统（PL/0子集）
class ValueType:
    INT = "int"
    BOOL = "bool"
    PROC = "proc"
    ERROR = "error" # 当发生类型错误时，用ERROR继续推进分析，避免级联崩溃




# 四元式表示：生成IR的唯一出口（集中管理编号与回填）
@dataclass
class Quad:
    op: str
    arg1: Any = None
    arg2: Any = None
    res: Any = None
    comment: str = ""

    def __str__(self) -> str:
        cmt = f"  ; {self.comment}" if self.comment else ""

        def fmt(x: Any) -> str:
            if x is None:
                return "_"
            return str(x)

        return f"({self.op:10s}, {fmt(self.arg1):>8s}, {fmt(self.arg2):>8s}, {fmt(self.res):>8s}){cmt}"


class QuadBuilder:
    """
    四元式发射器（Emitter/Builder）
    - 负责：追加四元式、维护序号、执行回填
    - 好处：把“发射细节”与“语义/语法决策”解耦
    """

    def __init__(self) -> None:
        """初始化四元式列表"""
        self.quads: List[Quad] = []

    def next_quad(self) -> int:
        """返回下一条四元式的序号（相当于当前“标签”位置）"""
        return len(self.quads)

    def emit(self, op: str, arg1: Any = None, arg2: Any = None, res: Any = None, comment: str = "") -> int:
        """
        发射一条四元式并返回其序号。
        - 对跳转：res 可先为 None，后续回填为目标序号
        """
        self.quads.append(Quad(op, arg1, arg2, res, comment))
        return len(self.quads) - 1

    def backpatch(self, addrs: Iterable[int], target: int) -> None:
        """
        回填：将一组“跳转占位”的res字段改写为target。
        - addrs：需要回填的四元式序号集合
        - target：跳转目标四元式序号
        """
        for i in addrs:
            if 0 <= i < len(self.quads):
                self.quads[i].res = target

    def patch_one(self, addr: int, target: int) -> None:
        """回填单条四元式（语义动作中常用的小工具）"""
        self.backpatch([addr], target)



# 控制流图 / 数据流图：用于优化、可视化与分析
@dataclass
class BasicBlock:
    """基本块：一段连续指令区间+前驱/后继集合"""
    bid: int
    start: int
    end: int  # inclusive
    succ: Set[int] = field(default_factory=set)
    pred: Set[int] = field(default_factory=set)

    def __str__(self) -> str:
        """基本块的紧凑表示：B<id> [start..end]"""
        return f"B{self.bid} [{self.start}..{self.end}]"


@dataclass
class ControlFlowGraph:
    """
    控制流图CFG：
    - blocks：基本块列表
    - leader_to_bid：leader 指令序号 -> 块编号 的映射（方便定位）
    """
    blocks: List[BasicBlock]
    leader_to_bid: Dict[int, int]

    def to_dot(self) -> str:
        """
        导出为 DOT（Graphviz）字符串，便于在报告中生成CFG图。
        用法：把返回字符串保存为.dot，再用graphviz渲染。
        """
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
    """
    数据流图DFG：
    - def_use_edges：def_quad_index -> use_quad_index 的边集合
    说明：这里的节点以“指令序号”表示，边刻画定义-使用依赖。
    """
    def_use_edges: Set[Tuple[int, int]] = field(default_factory=set)

    def to_dot(self) -> str:
        """导出为 DOT 字符串，便于可视化 def-use 关系"""
        lines = ["digraph DFG {", '  node [shape=circle];']
        for d, u in sorted(self.def_use_edges):
            lines.append(f"  n{d} -> n{u};")
        lines.append("}")
        return "\n".join(lines)



# 布尔表达式回填结构（用于if/while的跳转目标延迟确定）
@dataclass
class BoolPatch:
    """
    布尔表达式的回填信息：
    - truelist：条件为真时应跳转的指令序号列表（待回填）
    - falselist：条件为假时应跳转的指令序号列表（待回填）
    """
    truelist: List[int] = field(default_factory=list)
    falselist: List[int] = field(default_factory=list)



# 语义分析+四元式生成主类：一趟扫描（边解析边生成）
class PL0SemanticQuadGen:
    """
    一趟（边解析边生成）语义分析与四元式生成器。
    关键点：
    - 不新建符号表，必须复用语法阶段已建立的 SymbolTable
    - 进入过程时复用前端保存的作用域快照（确保声明信息一致）
    """
    def __init__(self, tokens: List[Token], symbol_table: SymbolTable) -> None:
        """保存 token 流与符号表，初始化发射器与错误列表"""
        self.tokens = tokens
        self.pos = 0
        self.tok: Optional[Token] = tokens[0] if tokens else None

        # 注意：这里不能new SymbolTable()，必须复用前端one-pass构建的符号表
        self.symtab = symbol_table

        self.qb = QuadBuilder()
        self.errors: List[CompileError] = []
        self.temp_counter = 0
    
    # Token游标与错误处理
    def advance(self) -> None:
        """前进一个token"""
        self.pos += 1
        self.tok = self.tokens[self.pos] if self.pos < len(self.tokens) else None

    def match(self, token_code: str) -> bool:
        """若当前token匹配token_code，则消费并返回 True，否则 False"""
        if self.tok and self.tok.token_code == token_code:
            self.advance()
            return True
        return False

    def expect(self, token_code: str, message: str) -> Optional[Token]:
        """
        期待某个 token_code：
        - 成功：返回该token并消费
        - 失败：记录错误并返回None（调用方可决定如何同步恢复）
        """
        if self.tok and self.tok.token_code == token_code:
            t = self.tok
            self.advance()
            return t
        self.error(message)
        return None

    def error(self, message: str, token: Optional[Token] = None) -> None:
        """记录一条编译错误（不抛异常，便于继续收集更多错误）"""
        t = token or self.tok
        if t:
            self.errors.append(CompileError(t.line, t.column, str(t.value), message))
        else:
            self.errors.append(CompileError(0, 0, "EOF", message))

    def sync_to(self, follow: Set[str]) -> None:
        """
        简单的错误恢复：跳过 token，直到遇到 follow 集合中的 token_code。
        目的：避免单个错误导致后续产生大量“连锁错误”。
        """
        while self.tok and self.tok.token_code not in follow:
            self.advance()

    # 符号表辅助工具（查找、限定名、临时变量）

    def lookup(self, name: str) -> Optional[SymbolEntry]:
        """在当前符号表（含作用域链）中查找标识符"""
        return self.symtab.lookup(name)

    def require_symbol(self, name: str, token: Optional[Token]) -> Optional[SymbolEntry]:
        """保证标识符已声明，否则记录错误"""
        e = self.lookup(name)
        if not e:
            self.error(f"未声明的标识符: {name}", token)
        return e

    def set_type(self, entry: SymbolEntry, ty: str) -> None:
        """为符号表条目写入/更新类型（前端条目上动态挂载字段）"""
        setattr(entry, "type", ty)

    def qualify(self, entry: SymbolEntry) -> str:
        """将符号条目转换为带层号的限定名，避免同名遮蔽冲突"""
        return f"{entry.name}@L{entry.level}"

    def new_temp(self) -> str:
        """生成一个新的临时变量名（同样带层号，利于 CFG/DFG 分析）"""
        self.temp_counter += 1
        return f"t{self.temp_counter}@L{self.symtab.level}"

    def finalize_scope_layout(self, param_count: int) -> None:
        """
        重新整理当前作用域内参数/局部变量的相对地址布局（更新已有符号项）。
        说明：
        - 参数：使用 -p..-1 这种相对偏移（便于与运行栈模型对应）
        - 局部变量：使用 3+j（预留静态链/动态链/返回地址等固定槽位）
        """
        scope = self.symtab.scopes[-1]
        params = sorted([e for e in scope.values() if e.kind == SymbolKind.PARAM],
                        key=lambda x: x.addr if x.addr is not None else 10**9)
        vars_ = sorted([e for e in scope.values() if e.kind == SymbolKind.VAR],
                       key=lambda x: x.addr if x.addr is not None else 10**9)

        # 参数使用 -p..-1（与本模块 IR/运行栈说明一致）
        for i, e in enumerate(params):
            e.addr = i - param_count
        # 局部变量使用 3+j
        for j, e in enumerate(vars_):
            e.addr = 3 + j

     # 编译入口
    def compile(self) -> Tuple[List[Quad], SymbolTable, List[CompileError], ControlFlowGraph, DataFlowGraph]:
        """
        编译入口：完成 prog()，并在结束后构建 CFG/DFG。
        返回：四元式序列、更新后的符号表、错误列表、CFG、DFG
        """
        self.prog()

        if self.tok and self.tok.token_code != "EOF":
            self.error("程序结束后有多余内容")

        cfg = build_cfg_quads(self.qb.quads)
        dfg = build_dfg_quads(self.qb.quads, cfg)
        return self.qb.quads, self.symtab, self.errors, cfg, dfg

    # 递归下降+翻译模式：按照PL/0语法逐层实现
    def prog(self) -> None:
        self.expect("PROGRAM", "程序应以 'program' 关键字开始")
        name_tok = self.expect("ID", "程序名应为标识符")
        prog_name = name_tok.value if name_tok else "<anon>"

        # 符号表中应已存在程序过程项（由 onepass 前端建立）
        if name_tok:
            e = self.require_symbol(prog_name, name_tok)
            if e and e.kind == SymbolKind.PROC:
                self.set_type(e, ValueType.PROC)
            elif e:
                self.error("程序名在符号表中不是过程项", name_tok)

        self.expect("SEMICOLON", "程序名后应跟分号 ';'")
        self.block(proc_name=prog_name, param_count=0)

        if not self.match("PERIOD"):
            self.error("程序应以句号 '.' 结束")
            self.sync_to({"PERIOD", "EOF"})
            if self.tok and self.tok.token_code == "PERIOD":
                self.advance()

    def block(self, *, proc_name: str, param_count: int) -> None:
        """
        <block> ::= [const-decl] [var-decl] {proc-decl} <body>
        同时承担：过程入口地址确定与 CALL 前向回填。
        """
        proc_entry = self.lookup(proc_name)
        if proc_entry and proc_entry.kind == SymbolKind.PROC:
            if proc_entry.addr is None:
                proc_entry.addr = self.qb.next_quad()
                patches = getattr(proc_entry, "_call_patches", None)
                if patches:
                    self.qb.backpatch(patches, proc_entry.addr)
                    proc_entry._call_patches = []
            self.set_type(proc_entry, ValueType.PROC)

        self.qb.emit("PROC_BEGIN", proc_name, None, None, comment=f"enter {proc_name}")
        #新增
        jmp_to_body = self.qb.emit("JMP", None, None, None, comment="skip proc-decls (backpatch to body)")
        if self.tok and self.tok.token_code == "CONST":
            self.condecl()
        if self.tok and self.tok.token_code == "VAR":
            self.vardecl()

        self.finalize_scope_layout(param_count=param_count)

        if self.tok and self.tok.token_code == "PROCEDURE":
            self.proc()
            while self.tok and self.tok.token_code == "SEMICOLON":
                self.advance()
                if self.tok and self.tok.token_code == "PROCEDURE":
                    self.proc()
                else:
                    break
        body_entry = self.qb.next_quad()
        self.qb.patch_one(jmp_to_body, body_entry)           
        self.body()
        self.qb.emit("PROC_END", proc_name, None, None, comment=f"exit {proc_name}")

    def condecl(self) -> None:
        """常量声明：const <const_def> {, <const_def>} ;"""
        self.expect("CONST", "常量声明应以 'const' 关键字开始")
        self.const_def()
        while self.tok and self.tok.token_code == "COMMA":
            self.advance()
            self.const_def()

        if not self.match("SEMICOLON"):
            self.error("常量声明后应跟分号 ';'")
            self.sync_to({"VAR", "PROCEDURE", "BEGIN", "EOF"})

    def const_def(self) -> None:
        """常量定义：<id> := <num>"""
        id_tok = self.expect("ID", "常量名应为标识符")
        if not id_tok:
            self.sync_to({"ASSIGN", "COMMA", "SEMICOLON", "VAR", "PROCEDURE", "BEGIN", "EOF"})
            return

        self.expect("ASSIGN", "常量定义应使用 ':=' 运算符")
        num_tok = self.expect("NUM", "常量值应为整数")

        e = self.require_symbol(id_tok.value, id_tok)
        if e and e.kind != SymbolKind.CONST:
            self.error("该标识符在符号表中不是常量", id_tok)
        if e:
            self.set_type(e, ValueType.INT)
        # 不强制比较常量值，避免不同实现导致的细节差异

    def vardecl(self) -> None:
        """变量声明：var <id> {, <id>} ;"""
        self.expect("VAR", "变量声明应以 'var' 关键字开始")

        first = self.expect("ID", "变量名应为标识符")
        if first:
            e = self.require_symbol(first.value, first)
            if e and e.kind != SymbolKind.VAR:
                self.error("该标识符在符号表中不是变量", first)
            if e:
                self.set_type(e, ValueType.INT)

        while self.tok and self.tok.token_code == "COMMA":
            self.advance()
            t = self.expect("ID", "变量名应为标识符")
            if not t:
                self.sync_to({"COMMA", "SEMICOLON", "EOF"})
                break
            e = self.require_symbol(t.value, t)
            if e and e.kind != SymbolKind.VAR:
                self.error("该标识符在符号表中不是变量", t)
            if e:
                self.set_type(e, ValueType.INT)

        if not self.match("SEMICOLON"):
            self.error("变量声明后应跟分号 ';'")
            self.sync_to({"PROCEDURE", "BEGIN", "EOF"})

    def proc(self) -> None:
        """
        过程声明：procedure <id> [( <id> {, <id>} )] ; <block>
        - 过程作用域由前端保存快照，这里进入“已存在的作用域”继续编译
        """
        self.expect("PROCEDURE", "过程声明应以 'procedure' 关键字开始")
        name_tok = self.expect("ID", "过程名应为标识符")
        if not name_tok:
            self.sync_to({"SEMICOLON", "CONST", "VAR", "PROCEDURE", "BEGIN", "EOF"})
            return

        proc_name = name_tok.value
        entry = self.require_symbol(proc_name, name_tok)
        if entry and entry.kind != SymbolKind.PROC:
            self.error("过程名在符号表中不是过程项", name_tok)
            entry = None

        params_from_src: List[str] = []
        if self.tok and self.tok.token_code == "LPAREN":
            self.advance()
            if self.tok and self.tok.token_code != "RPAREN":
                p = self.expect("ID", "过程形参应为标识符")
                if p:
                    params_from_src.append(p.value)
                while self.tok and self.tok.token_code == "COMMA":
                    self.advance()
                    p2 = self.expect("ID", "过程形参应为标识符")
                    if p2:
                        params_from_src.append(p2.value)
                    else:
                        self.sync_to({"COMMA", "RPAREN", "SEMICOLON", "EOF"})
                        break
            self.expect("RPAREN", "过程形参表应以右括号 ')' 结束")

        if entry:
            if list(entry.params) != params_from_src:
                self.error(
                    f"过程 '{proc_name}' 的形参列表与符号表不一致: 源码={params_from_src}，符号表={list(entry.params)}",
                    name_tok,
                )
            self.set_type(entry, ValueType.PROC)

        self.expect("SEMICOLON", "过程名后应跟分号 ';'")

        # 进入“复用的”过程作用域（由 onepass 前端保存）
        if not entry:
            # 没有符号项就只能同步跳过块
            self.sync_to({"BEGIN", "CONST", "VAR", "PROCEDURE", "END", "SEMICOLON", "EOF"})
            return

        scope_snapshot = getattr(entry, "_scope", None)
        if scope_snapshot is None:
            self.error(
                f"过程 '{proc_name}' 没有保存的作用域快照（请使用 pl0_frontend_onepass_patched.py）",
                name_tok,
            )
            return

        self.symtab.enter_existing_scope(scope_snapshot)
        try:
            self.block(proc_name=proc_name, param_count=len(entry.params))
        finally:
            self.symtab.exit_scope()

    def body(self) -> None:
        """复合语句：begin <statement> { ; <statement> } end"""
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
        """
        语句翻译（语义动作入口）：赋值 / if / while / call / read / write / begin...end。
        """
        if not self.tok:
            self.error("期望语句但到达文件末尾")
            return

        tk = self.tok.token_code

        # assignment: <id> := <exp>
        if tk == "ID":
            id_tok = self.tok
            self.advance()

            target = self.require_symbol(id_tok.value, id_tok)
            if target and target.kind == SymbolKind.CONST:
                self.error("常量不能被赋值", id_tok)
            if target and target.kind == SymbolKind.PROC:
                self.error("过程名不能出现在赋值左值位置", id_tok)

            self.expect("ASSIGN", "赋值语句应使用 ':=' 运算符")
            place, ty = self.exp()
            if ty != ValueType.INT and ty != ValueType.ERROR:
                self.error("赋值右侧应为整数表达式", id_tok)

            if target and target.kind in {SymbolKind.VAR, SymbolKind.PARAM}:
                self.qb.emit(":=", place, None, self.qualify(target), comment=f"{target.name} :=")
            return

        # if <lexp> then <statement> [else <statement>]
        if tk == "IF":
            self.advance()
            bp = self.lexp()
            if bp is None:
                self.sync_to_statement_start()
                return

            self.expect("THEN", "if语句的条件后应跟 'then' 关键字")
            then_entry = self.qb.next_quad()
            self.qb.backpatch(bp.truelist, then_entry)
            self.statement()

            if self.tok and self.tok.token_code == "ELSE":
                jmp_over_else = self.qb.emit("JMP", None, None, None, comment="if: jump over else (backpatch)")
                else_entry = self.qb.next_quad()
                self.qb.backpatch(bp.falselist, else_entry)
                self.advance()
                self.statement()
                after_else = self.qb.next_quad()
                self.qb.patch_one(jmp_over_else, after_else)
            else:
                after_then = self.qb.next_quad()
                self.qb.backpatch(bp.falselist, after_then)
            return

        # while <lexp> do <statement>
        if tk == "WHILE":
            self.advance()
            loop_start = self.qb.next_quad()
            bp = self.lexp()
            if bp is None:
                self.sync_to_statement_start()
                return

            self.expect("DO", "while语句的条件后应跟 'do' 关键字")
            body_entry = self.qb.next_quad()
            self.qb.backpatch(bp.truelist, body_entry)
            self.statement()
            self.qb.emit("JMP", None, None, loop_start, comment="while: back to start")
            loop_end = self.qb.next_quad()
            self.qb.backpatch(bp.falselist, loop_end)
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

            actuals: List[Any] = []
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
                self.expect("RPAREN", "call语句实参表应以右括号 ')' 结束")

            if proc_entry:
                formal_count = len(proc_entry.params)
                if len(actuals) != formal_count:
                    self.error(f"过程 '{proc_entry.name}' 形参个数为 {formal_count}，但实参个数为 {len(actuals)}", name_tok)

                for i, a in enumerate(actuals):
                    self.qb.emit("PARAM", a, i, None, comment=f"arg{i}")

                target_addr = proc_entry.addr if proc_entry.addr is not None else None
                call_i = self.qb.emit("CALL", proc_entry.name, len(actuals), target_addr, comment=f"call {proc_entry.name}")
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

            self.expect("RPAREN", "read语句后应跟右括号 ')'")
            return

        # write ( <exp> {, <exp>} )
        if tk == "WRITE":
            write_tok = self.tok
            self.advance()
            self.expect("LPAREN", "write语句后应跟左括号 '('")

            p, ty = self.exp()
            if ty != ValueType.INT and ty != ValueType.ERROR:
                self.error("write 只能输出整数表达式", write_tok)
            self.qb.emit("WRITE", p, None, None, comment="write")

            while self.tok and self.tok.token_code == "COMMA":
                self.advance()
                p2, ty2 = self.exp()
                if ty2 != ValueType.INT and ty2 != ValueType.ERROR:
                    self.error("write 只能输出整数表达式", write_tok)
                self.qb.emit("WRITE", p2, None, None, comment="write")

            self.expect("RPAREN", "write语句后应跟右括号 ')'")
            return

        if tk == "BEGIN":
            self.body()
            return

        self.error(f"期望语句，但发现 '{self.tok.value}'")
        self.sync_to_statement_end()

    def emit_read_id(self, id_tok: Token) -> None:
        """read 中处理单个标识符：校验可写性并发射 READ"""
        e = self.require_symbol(id_tok.value, id_tok)
        if not e:
            return
        if e.kind == SymbolKind.CONST:
            self.error("read 不能读入到常量", id_tok)
            return
        if e.kind == SymbolKind.PROC:
            self.error("read 不能读入到过程名", id_tok)
            return
        self.qb.emit("READ", None, None, self.qualify(e), comment=f"read {e.name}")

    def lexp(self) -> Optional[BoolPatch]:
        """关系/odd 表达式翻译：返回 BoolPatch 以支持回填"""
        if self.tok and self.tok.token_code == "ODD":
            odd_tok = self.tok
            self.advance()
            p, ty = self.exp()
            if ty != ValueType.INT and ty != ValueType.ERROR:
                self.error("odd 的操作数应为整数表达式", odd_tok)
            i = self.qb.emit("JODD", p, None, None, comment="if odd goto _ (backpatch)")
            j = self.qb.emit("JMP", None, None, None, comment="odd: false goto _ (backpatch)")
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
        jtrue = self.qb.emit(rel_map[op_tok.token_code], left_p, right_p, None, comment=f"if {op_tok.value} goto _")
        jfalse = self.qb.emit("JMP", None, None, None, comment="false goto _")
        return BoolPatch(truelist=[jtrue], falselist=[jfalse])

    def exp(self) -> Tuple[Any, str]:
        """表达式：exp -> [ + | - ] term { (+|-) term }"""
        sign = None
        if self.tok and self.tok.token_code in {"PLUS", "MINUS"}:
            sign = self.tok.token_code
            self.advance()

        place, ty = self.term()

        if sign == "MINUS":
            if ty == ValueType.INT:
                t = self.new_temp()
                self.qb.emit("-", place, None, t, comment="unary -")
                place = t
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
                t = self.new_temp()
                self.qb.emit("+" if op == "PLUS" else "-", place, r_place, t, comment="+" if op == "PLUS" else "-")
                place = t
            else:
                place = self.new_temp()

        return place, (ValueType.INT if ty != ValueType.ERROR else ValueType.ERROR)

    def term(self) -> Tuple[Any, str]:
        """项：term -> factor { (*|/) factor }"""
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
                t = self.new_temp()
                self.qb.emit("*" if op == "MUL" else "/", place, r_place, t, comment="*" if op == "MUL" else "/")
                place = t
            else:
                place = self.new_temp()

        return place, (ValueType.INT if ty != ValueType.ERROR else ValueType.ERROR)

    def factor(self) -> Tuple[Any, str]:
        """因子：id | num | ( exp )"""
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

    def sync_to_statement_end(self) -> None:
        """同步到语句边界：; end else do then . EOF"""
        self.sync_to({"SEMICOLON", "END", "ELSE", "DO", "THEN", "PERIOD", "EOF"})

    def sync_to_statement_start(self) -> None:
        """同步到“可能的语句起始 token”"""
        self.sync_to({"ID", "IF", "WHILE", "CALL", "READ", "WRITE", "BEGIN", "EOF"})

    def sync_to_factor_end(self) -> None:
        """同步到“可能结束因子”的 token 集（便于继续解析表达式）"""
        self.sync_to({"MUL", "DIV", "PLUS", "MINUS", "SEMICOLON", "END", "RPAREN",
                      "COMMA", "EQ", "NE", "LT", "LE", "GT", "GE", "THEN", "DO", "PERIOD", "EOF"})



# 将线性四元式提升为图结构（支撑优化与展示）
def build_cfg_quads(quads: List[Quad]) -> ControlFlowGraph:
    if not quads:
        return ControlFlowGraph(blocks=[], leader_to_bid={})

    leaders: Set[int] = {0}

    for i, q in enumerate(quads):
        if q.op == "PROC_BEGIN":
            leaders.add(i)

    for i, q in enumerate(quads):
        if q.op in {"JMP", "JODD", "J<", "J<=", "J>", "J>=", "J=", "J<>"}:
            if isinstance(q.res, int) and 0 <= q.res < len(quads):
                leaders.add(q.res)
            if i + 1 < len(quads):
                leaders.add(i + 1)

    sorted_leaders = sorted(leaders)
    blocks: List[BasicBlock] = []
    leader_to_bid: Dict[int, int] = {}
    for bid, start in enumerate(sorted_leaders):
        end = (sorted_leaders[bid + 1] - 1) if bid + 1 < len(sorted_leaders) else len(quads) - 1
        b = BasicBlock(bid=bid, start=start, end=end)
        blocks.append(b)
        leader_to_bid[start] = bid

    def block_of(pc: int) -> int:
        for b in blocks:
            if b.start <= pc <= b.end:
                return b.bid
        return 0

    for b in blocks:
        last = quads[b.end]
        if last.op == "JMP":
            if isinstance(last.res, int):
                b.succ.add(block_of(last.res))
        elif last.op in {"JODD", "J<", "J<=", "J>", "J>=", "J=", "J<>"}:
            if isinstance(last.res, int):
                b.succ.add(block_of(last.res))
            if b.end + 1 < len(quads):
                b.succ.add(block_of(b.end + 1))
        elif last.op == "PROC_END":
            pass
        else:
            if b.end + 1 < len(quads):
                b.succ.add(block_of(b.end + 1))

    for b in blocks:
        for s in b.succ:
            blocks[s].pred.add(b.bid)

    return ControlFlowGraph(blocks=blocks, leader_to_bid=leader_to_bid)


def build_dfg_quads(quads: List[Quad], cfg: ControlFlowGraph) -> DataFlowGraph:
    """构建 def-use 数据流图 DFG：reaching definitions + 指令级连边"""

    def is_var(x: Any) -> bool:
        """判断是否为变量/临时变量（带 @L 层号）"""
        return isinstance(x, str) and "@" in x

    def defs(q: Quad) -> Optional[str]:
        """提取定义变量（def）"""
        if q.op in {":=", "+", "-", "*", "/", "READ"}:
            return q.res if is_var(q.res) else None
        return None

    def uses(q: Quad) -> List[str]:
        """提取使用变量（use）"""
        u: List[str] = []
        if q.op in {":=", "WRITE", "PARAM"}:
            if is_var(q.arg1):
                u.append(q.arg1)
        elif q.op in {"+", "-", "*", "/"}:
            if is_var(q.arg1):
                u.append(q.arg1)
            if is_var(q.arg2):
                u.append(q.arg2)
        elif q.op in {"JODD"}:
            if is_var(q.arg1):
                u.append(q.arg1)
        elif q.op in {"J<", "J<=", "J>", "J>=", "J=", "J<>"}:
            if is_var(q.arg1):
                u.append(q.arg1)
            if is_var(q.arg2):
                u.append(q.arg2)
        return u


    # 1. 收集所有定义点
    all_defs_by_var: Dict[str, Set[int]] = {}
    for i, q in enumerate(quads):
        d = defs(q)
        if d:
            all_defs_by_var.setdefault(d, set()).add(i)


    # 2. 块级 gen/kill 分析（保留）
    gen: List[Set[int]] = [set() for _ in cfg.blocks]
    kill: List[Set[int]] = [set() for _ in cfg.blocks]

    for b in cfg.blocks:
        last_def: Dict[str, int] = {}
        for i in range(b.start, b.end + 1):
            d = defs(quads[i])
            if d:
                last_def[d] = i
        for v, d_i in last_def.items():
            gen[b.bid].add(d_i)
            kill[b.bid].update(all_defs_by_var.get(v, set()) - {d_i})


    # 3. 块级迭代（计算 reaching definitions）
    IN: List[Set[int]] = [set() for _ in cfg.blocks]
    OUT: List[Set[int]] = [set() for _ in cfg.blocks]

    changed = True
    while changed:
        changed = False
        for b in cfg.blocks:
            new_in: Set[int] = set()
            for p in b.pred:
                new_in |= OUT[p]
            new_out = gen[b.bid] | (new_in - kill[b.bid])
            if new_in != IN[b.bid] or new_out != OUT[b.bid]:
                IN[b.bid], OUT[b.bid] = new_in, new_out
                changed = True


    # 4. 精确 def-use 边（指令级）
    def_to_var: Dict[int, str] = {}
    for v, ds in all_defs_by_var.items():
        for d_i in ds:
            def_to_var[d_i] = v

    edges: Set[Tuple[int, int]] = set()
    for b in cfg.blocks:
        # 初始化：块入口能到达的定义
        active_defs: Dict[str, Set[int]] = {}
        for d_i in IN[b.bid]:
            v = def_to_var.get(d_i)
            if v:
                active_defs.setdefault(v, set()).add(d_i)

        # 顺序扫描块内部每条指令
        for i in range(b.start, b.end + 1):
            q = quads[i]
            # 对使用变量：从所有当前活动定义连边
            for var in uses(q):
                for d_i in sorted(active_defs.get(var, set())):
                    edges.add((d_i, i))
            # 更新定义点
            d = defs(q)
            if d:
                active_defs[d] = {i}

    return DataFlowGraph(def_use_edges=edges)

def format_quad_listing(quads: List[Quad]) -> str:
    """将四元式列表格式化为带序号的多行文本（便于展示）"""
    return "\n".join([f"{i:04d}: {q}" for i, q in enumerate(quads)])
