from __future__ import annotations
from dataclasses import dataclass, field
from enum import Enum
from typing import Dict, List, Optional, Set, Tuple, Any
from lexical_analysis import LexicalAnalyzer, Token

# AST节点类
@dataclass
class ASTNode:
    kind: str
    token: Optional[Token] = None
    value: Optional[str] = None
    children: List["ASTNode"] = field(default_factory=list)
    attrs: Dict[str, Any] = field(default_factory=dict)

    # 添加一个或多个子节点到当前节点，支持链式调用
    def add(self, *nodes: Optional["ASTNode"]) -> "ASTNode":
        for n in nodes:
            if n is not None:
                self.children.append(n)
        return self

    # 以可读的树形格式打印AST，显示节点类型、值和位置信息
    def pretty(self, indent: str = "", is_last: bool = True) -> str:
        # 紧凑的树状结构输出
        head = f"{self.kind}"
        if self.value is not None:
            head += f"({self.value})"
        if self.token and (self.token.line or self.token.column):
            head += f"@{self.token.line}:{self.token.column}"
        lines = [indent + ("└─ " if is_last else "├─ ") + head]
        child_indent = indent + ("   " if is_last else "│  ")
        for i, c in enumerate(self.children):
            lines.append(c.pretty(child_indent, i == len(self.children) - 1))
        return "\n".join(lines)

# 符号种类枚举，定义PL/0语言支持的符号类型
class SymbolKind(str, Enum):
    CONST = "const"
    VAR = "var"
    PROC = "procedure"
    PARAM = "param"


# 符号表条目类，表示符号表中的一项记录
@dataclass
class SymbolEntry:
    name: str
    kind: SymbolKind
    level: int
    value: Optional[int] = None
    addr: Optional[int] = None
    params: List[str] = field(default_factory=list)
    defined_at: Optional[Tuple[int, int]] = None


# 符号表类，管理嵌套作用域中的符号信息
class SymbolTable:
    # 初始化符号表，创建全局作用域并设置相关数据结构
    def __init__(self) -> None:
        self.scopes: List[Dict[str, SymbolEntry]] = []
        self.addr_counters: List[int] = []
        self.warnings: List[str] = []
        self.enter_scope()

    # 获取当前作用域层级（0表示全局作用域）
    @property
    def level(self) -> int:
        return len(self.scopes) - 1

    # 进入新的作用域，创建新的符号表层和地址计数器
    def enter_scope(self) -> None:
        self.scopes.append({})
        self.addr_counters.append(0)

    # 进入已存在的作用域，主要用于后续语义分析阶段重用之前分析过的过程作用域
    def enter_existing_scope(self, scope: Dict[str, "SymbolEntry"]) -> None:
        self.scopes.append(scope)
        self.addr_counters.append(0)

    # 退出当前作用域，返回被退出的作用域字典供后续使用
    def exit_scope(self) -> Dict[str, SymbolEntry]:
        self.addr_counters.pop()
        return self.scopes.pop()

    # 在当前作用域（最内层）中查找符号，不检查外层作用域
    def lookup_current(self, name: str) -> Optional[SymbolEntry]:
        return self.scopes[-1].get(name)

    # 定义符号的通用方法，支持错误、警告和允许覆盖三种重复定义处理策略
    def define(self, e: SymbolEntry, *, on_duplicate: str = "error") -> bool:
        cur = self.scopes[-1]
        if e.name in cur:
            old = cur[e.name]
            msg = f"重复声明: {e.name}，原定义 level={old.level} at={old.defined_at}，新定义 level={e.level} at={e.defined_at}"
            if on_duplicate == "allow":
                cur[e.name] = e
                return True
            if on_duplicate == "warn":
                self.warnings.append(msg)
                return False
            # 默认处理方式：报错
            raise ValueError(msg)

        cur[e.name] = e
        return True

    # 定义常量符号，常量的值在编译时确定，不分配存储地址
    def define_const(self, name: str, value: Optional[int], token: Optional[Token]) -> SymbolEntry:
        e = SymbolEntry(
            name=name,
            kind=SymbolKind.CONST,
            level=self.level,
            value=value,
            addr=None,
            params=[],
            defined_at=(token.line, token.column) if token else None,
        )
        self.define(e, on_duplicate="warn")
        return e

    # 定义变量符号，为变量分配存储地址，地址计数器自动递增
    def define_var(self, name: str, token: Optional[Token]) -> SymbolEntry:
        addr = self.addr_counters[-1]
        self.addr_counters[-1] += 1
        e = SymbolEntry(
            name=name,
            kind=SymbolKind.VAR,
            level=self.level,
            value=None,
            addr=addr,
            params=[],
            defined_at=(token.line, token.column) if token else None,
        )
        self.define(e, on_duplicate="warn")
        return e

    # 定义过程参数符号，参数与变量类似但具有不同的符号类型
    def define_param(self, name: str, token: Optional[Token]) -> SymbolEntry:
        addr = self.addr_counters[-1]
        self.addr_counters[-1] += 1
        e = SymbolEntry(
            name=name,
            kind=SymbolKind.PARAM,
            level=self.level,
            value=None,
            addr=addr,
            params=[],
            defined_at=(token.line, token.column) if token else None,
        )
        self.define(e, on_duplicate="warn")
        return e

    # 定义过程符号，记录过程名称和参数列表，不分配存储地址
    def define_proc(self, name: str, params: List[str], token: Optional[Token]) -> SymbolEntry:
        e = SymbolEntry(
            name=name,
            kind=SymbolKind.PROC,
            level=self.level,
            value=None,
            addr=None,
            params=list(params),
            defined_at=(token.line, token.column) if token else None,
        )
        self.define(e, on_duplicate="warn")
        return e

    # 在所有作用域中从内到外查找符号，支持嵌套作用域的符号解析
    def lookup(self, name: str) -> Optional[SymbolEntry]:
        for scope in reversed(self.scopes):
            if name in scope:
                return scope[name]
        return None

    # 打印整个符号表的内容，包括所有作用层级的符号信息
    def dump(self) -> str:
        lines: List[str] = []
        for lvl, scope in enumerate(self.scopes):
            lines.append(f"== Scope level {lvl} ==")
            for name, e in scope.items():
                lines.append(
                    f"{name:12s} kind={e.kind.value:9s} level={e.level} value={e.value} addr={e.addr} params={e.params}"
                )
        return "\n".join(lines)

# 语法错误信息类，记录语法分析过程中发现的错误位置和描述
@dataclass
class SyntaxErrorInfo:
    line: int
    column: int
    token_value: str
    message: str

    # 格式化错误信息为可读字符串，包含位置信息和错误描述
    def __str__(self) -> str:
        if self.line == 0 and self.column == 0:
            location = "文件末尾"
        else:
            location = f"第{self.line}行, 第{self.column}列"
        return f"{location}: {self.message} (当前词素: '{self.token_value}')"

# PL/0单遍语法分析器类，同时进行语法分析和符号表构建
class PL0OnePassParser:
    # 初始化分析器，设置token流、当前位置和错误收集
    def __init__(self, tokens: List[Token]) -> None:
        self.tokens = tokens
        self.current_pos = 0
        self.current_token: Optional[Token] = tokens[0] if tokens else None
        self.errors: List[SyntaxErrorInfo] = []
        self.symtab = SymbolTable()

    # 前进到下一个token，如果已到末尾则设为None
    def advance(self) -> None:
        self.current_pos += 1
        self.current_token = self.tokens[self.current_pos] if self.current_pos < len(self.tokens) else None

    # 检查当前token是否与指定类型匹配，如果匹配则前进并返回True
    def match(self, token_code: str) -> bool:
        if self.current_token and self.current_token.token_code == token_code:
            self.advance()
            return True
        return False

    # 记录语法错误，可选择指定具体token或使用当前token
    def error(self, message: str, token: Optional[Token] = None) -> None:
        tok = token or self.current_token
        if tok:
            self.errors.append(SyntaxErrorInfo(tok.line, tok.column, tok.value, message))
        else:
            self.errors.append(SyntaxErrorInfo(0, 0, "EOF", message))

    # 期望当前token是指定类型，如果是则前进并返回该token，否则记录错误
    def expect(self, token_code: str, message: str) -> Optional[Token]:
        if self.current_token and self.current_token.token_code == token_code:
            tok = self.current_token
            self.advance()
            return tok
        self.error(message)
        return None

    # 同步恢复函数：跳过token直到遇到follow_set中的token之一
    def sync_to(self, follow_set: Set[str]) -> None:
        while self.current_token and self.current_token.token_code not in follow_set:
            self.advance()

    # 主解析函数：解析整个程序，返回AST根节点、符号表和错误列表
    def parse(self) -> Tuple[Optional[ASTNode], SymbolTable, List[SyntaxErrorInfo]]:
        root = self.prog()
        # 消耗后续的无效token，检查程序结束后是否有多余内容
        if self.current_token and self.current_token.token_code != "EOF":
            self.error("程序结束后有多余内容")
        return root, self.symtab, self.errors


    # 解析程序：<prog> → program <id> ; <block> .
    def prog(self) -> Optional[ASTNode]:
        prog_node = ASTNode("Prog")

        self.expect("PROGRAM", "程序应以 'program' 关键字开始")
        name_tok = self.expect("ID", "程序名应为标识符")
        if name_tok:
            prog_node.value = name_tok.value
            # 将程序名作为过程符号定义在第0层作用域（可选）
            self.symtab.define_proc(name_tok.value, params=[], token=name_tok)

        self.expect("SEMICOLON", "程序名后应跟分号 ';'")
        blk = self.block()
        prog_node.add(blk)

        # 匹配句号，如果缺失则尝试恢复并记录错误
        if not self.match("PERIOD"):
            self.error("程序应以句号 '.' 结束")
            self.sync_to({"PERIOD", "EOF"})
            if self.current_token and self.current_token.token_code == "PERIOD":
                self.advance()

        return prog_node

    # 解析块：<block> → [<condecl>] [<vardecl>] [<proc>] <body>
    def block(self) -> Optional[ASTNode]:
        blk = ASTNode("Block")

        if self.current_token and self.current_token.token_code == "CONST":
            blk.add(self.condecl())

        if self.current_token and self.current_token.token_code == "VAR":
            blk.add(self.vardecl())

        # 解析过程列表：支持多个过程声明，用分号分隔
        if self.current_token and self.current_token.token_code == "PROCEDURE":
            procs = ASTNode("ProcList")
            procs.add(self.proc())
            # 你的BNF规则: { ; <proc> }  仅当下一个token是PROCEDURE时才继续
            while self.current_token and self.current_token.token_code == "SEMICOLON":
                next_pos = self.current_pos + 1
                next_code = self.tokens[next_pos].token_code if next_pos < len(self.tokens) else None
                if next_code == "PROCEDURE":
                    self.advance()  # 吃掉';'
                    procs.add(self.proc())
                else:
                    break
            blk.add(procs)

        # 允许：过程声明结束后出现多余分号，跳过这些分号
        while self.current_token and self.current_token.token_code == "SEMICOLON":
            self.advance()

        blk.add(self.body())
        return blk

    # 解析常量声明：<condecl> → const <const> {, <const>} ;
    def condecl(self) -> Optional[ASTNode]:
        node = ASTNode("ConstDecl")
        self.expect("CONST", "常量声明应以 'const' 关键字开始")

        node.add(self.const_def())
        while self.current_token and self.current_token.token_code == "COMMA":
            self.advance()
            node.add(self.const_def())

        if not self.match("SEMICOLON"):
            self.error("常量声明后应跟分号 ';'")
            self.sync_to({"VAR", "PROCEDURE", "BEGIN", "EOF"})
        return node

    # 解析常量定义：<const> → <id> := <integer>
    def const_def(self) -> Optional[ASTNode]:
        node = ASTNode("ConstDef")
        id_tok = self.expect("ID", "常量名应为标识符")
        if not id_tok:
            self.sync_to({"ASSIGN", "COMMA", "SEMICOLON", "VAR", "PROCEDURE", "BEGIN", "EOF"})
            return node

        node.add(ASTNode("Id", token=id_tok, value=id_tok.value))

        if not self.match("ASSIGN"):
            self.error("常量定义应使用 ':=' 运算符")
            self.sync_to({"NUM", "COMMA", "SEMICOLON", "VAR", "PROCEDURE", "BEGIN", "EOF"})
            return node

        num_tok = self.expect("NUM", "常量值应为整数")
        const_value: Optional[int] = None
        if num_tok:
            node.add(ASTNode("Int", token=num_tok, value=num_tok.value))
            try:
                const_value = int(num_tok.value)
            except Exception:
                const_value = None

        # 单遍编译：立即在符号表中定义常量
        self.symtab.define_const(id_tok.value, const_value, id_tok)
        return node

    # 解析变量声明：<vardecl> → var <id> {, <id>} ;
    def vardecl(self) -> Optional[ASTNode]:
        node = ASTNode("VarDecl")
        self.expect("VAR", "变量声明应以 'var' 关键字开始")

        first = self.expect("ID", "变量名应为标识符")
        if not first:
            self.sync_to({"COMMA", "SEMICOLON", "PROCEDURE", "BEGIN", "EOF"})
            return node

        node.add(ASTNode("Id", token=first, value=first.value))
        self.symtab.define_var(first.value, first)

        while self.current_token and self.current_token.token_code == "COMMA":
            self.advance()
            t = self.expect("ID", "变量名应为标识符")
            if not t:
                self.sync_to({"COMMA", "SEMICOLON", "EOF"})
                break
            node.add(ASTNode("Id", token=t, value=t.value))
            self.symtab.define_var(t.value, t)

        if not self.match("SEMICOLON"):
            self.error("变量声明后应跟分号 ';'")
            self.sync_to({"PROCEDURE", "BEGIN", "EOF"})
        return node

    # 解析过程声明：扩展语法，支持带参数的过程
    def proc(self) -> Optional[ASTNode]:
        node = ASTNode("Procedure")

        self.expect("PROCEDURE", "过程声明应以 'procedure' 关键字开始")
        name_tok = self.expect("ID", "过程名应为标识符")
        if not name_tok:
            self.sync_to({"SEMICOLON", "CONST", "VAR", "PROCEDURE", "BEGIN", "EOF"})
            return node

        node.value = name_tok.value
        params: List[str] = []

        # 可选参数列表（括号内）
        if self.current_token and self.current_token.token_code == "LPAREN":
            self.advance()
            param_list_node = ASTNode("Params")

            if self.current_token and self.current_token.token_code != "RPAREN":
                p = self.expect("ID", "过程形参应为标识符")
                if p:
                    params.append(p.value)
                    param_list_node.add(ASTNode("Id", token=p, value=p.value))
                while self.current_token and self.current_token.token_code == "COMMA":
                    self.advance()
                    p2 = self.expect("ID", "过程形参应为标识符")
                    if p2:
                        params.append(p2.value)
                        param_list_node.add(ASTNode("Id", token=p2, value=p2.value))
                    else:
                        self.sync_to({"COMMA", "RPAREN", "SEMICOLON", "EOF"})
                        break

            if not self.match("RPAREN"):
                self.error("过程形参表应以右括号 ')' 结束")
                self.sync_to({"SEMICOLON", "CONST", "VAR", "PROCEDURE", "BEGIN", "EOF"})

            node.add(param_list_node)

        # 在进入过程作用域前，在当前（外层）作用域定义过程符号（支持递归调用）
        proc_entry = self.symtab.define_proc(name_tok.value, params=params, token=name_tok)

        if not self.match("SEMICOLON"):
            self.error("过程名后应跟分号 ';'")
            self.sync_to({"CONST", "VAR", "PROCEDURE", "BEGIN", "EOF"})

        # 进入过程作用域
        self.symtab.enter_scope()
        # 参数占用低地址，在符号表中定义形式参数
        for pn in params:
            # 这里没有每个参数的具体token；如果需要可以从节点子节点查找
            self.symtab.define_param(pn, token=None)

        block_node = self.block()
        node.add(block_node)

        # 退出过程作用域（但保留作用域字典供后续语义阶段使用）
        popped_scope = self.symtab.exit_scope()
        # 将退出的作用域附加到过程条目，供后续阶段重用
        setattr(proc_entry, "_scope", popped_scope)
        return node

    # 解析复合语句（程序体）：<body> → begin <statement> { ; <statement> } end
    def body(self) -> Optional[ASTNode]:
        node = ASTNode("Body")
        self.expect("BEGIN", "复合语句应以 'begin' 关键字开始")

        node.add(self.statement())

        stmt_start = {"ID", "IF", "WHILE", "CALL", "READ", "WRITE", "BEGIN"}
        while self.current_token:
            if self.current_token.token_code == "SEMICOLON":
                self.advance()
                if self.current_token and self.current_token.token_code == "END":
                    break
                node.add(self.statement())
                continue

            if self.current_token.token_code in stmt_start:
                self.error("语句之间缺少分号 ';'")
                node.add(self.statement())
                continue
            break

        self.expect("END", "复合语句应以 'end' 关键字结束")
        return node

    # 解析语句：支持赋值、条件、循环、调用、输入输出和复合语句
    def statement(self) -> Optional[ASTNode]:
        if not self.current_token:
            self.error("期望语句但到达文件末尾")
            return ASTNode("StmtError")

        tk = self.current_token.token_code

        if tk == "ID":
            # <id> := <exp>
            id_tok = self.current_token
            self.advance()
            node = ASTNode("Assign").add(ASTNode("Id", token=id_tok, value=id_tok.value))

            if not self.match("ASSIGN"):
                self.error("赋值语句应使用 ':=' 运算符")
                self.sync_to({"ID", "NUM", "LPAREN", "PLUS", "MINUS",
                              "SEMICOLON", "END", "ELSE", "DO", "THEN", "EOF"})
                return node

            node.add(self.exp())
            return node

        if tk == "IF":
            self.advance()
            node = ASTNode("If")
            node.add(self.lexp())

            if not self.match("THEN"):
                self.error("if语句的条件后应跟 'then' 关键字")
                self.sync_to_statement_start()
                return node

            node.add(self.statement())
            if self.current_token and self.current_token.token_code == "ELSE":
                self.advance()
                node.add(self.statement())
            return node

        if tk == "WHILE":
            self.advance()
            node = ASTNode("While")
            node.add(self.lexp())

            if not self.match("DO"):
                self.error("while语句的条件后应跟 'do' 关键字")
                self.sync_to_statement_start()
                return node

            node.add(self.statement())
            return node

        if tk == "CALL":
            self.advance()
            node = ASTNode("Call")
            name_tok = self.expect("ID", "call语句后应跟过程名")
            if name_tok:
                node.add(ASTNode("Id", token=name_tok, value=name_tok.value))

            # 可选参数列表：( <exp> {, <exp>} )
            if self.current_token and self.current_token.token_code == "LPAREN":
                self.advance()
                args = ASTNode("Args")
                if self.current_token and self.current_token.token_code != "RPAREN":
                    args.add(self.exp())
                    while self.current_token and self.current_token.token_code == "COMMA":
                        self.advance()
                        args.add(self.exp())
                node.add(args)
                if not self.match("RPAREN"):
                    self.error("call语句实参表应以右括号 ')' 结束")
                    self.sync_to_statement_end()
            return node

        if tk == "READ":
            self.advance()
            node = ASTNode("Read")
            self.expect("LPAREN", "read语句后应跟左括号 '('")
            ids = ASTNode("IdList")
            t = self.expect("ID", "read语句中期望标识符")
            if t:
                ids.add(ASTNode("Id", token=t, value=t.value))
            while self.current_token and self.current_token.token_code == "COMMA":
                self.advance()
                t2 = self.expect("ID", "read语句中期望标识符")
                if t2:
                    ids.add(ASTNode("Id", token=t2, value=t2.value))
                else:
                    self.sync_to({"COMMA", "RPAREN", "EOF"})
                    break
            node.add(ids)
            if not self.match("RPAREN"):
                self.error("read语句后应跟右括号 ')'")
                self.sync_to_statement_end()
            return node

        if tk == "WRITE":
            self.advance()
            node = ASTNode("Write")
            self.expect("LPAREN", "write语句后应跟左括号 '('")
            args = ASTNode("Args")
            args.add(self.exp())
            while self.current_token and self.current_token.token_code == "COMMA":
                self.advance()
                args.add(self.exp())
            node.add(args)
            if not self.match("RPAREN"):
                self.error("write语句后应跟右括号 ')'")
                self.sync_to_statement_end()
            return node

        if tk == "BEGIN":
            return self.body()

        self.error(f"期望语句，但发现 '{self.current_token.value}'")
        self.sync_to_statement_end()
        return ASTNode("StmtError")

    # 解析逻辑表达式：<lexp> → <exp> <lop> <exp> | odd <exp>
    def lexp(self) -> Optional[ASTNode]:
        node = ASTNode("LExp")
        if self.current_token and self.current_token.token_code == "ODD":
            odd_tok = self.current_token
            self.advance()
            node.add(ASTNode("Odd", token=odd_tok, value="odd"))
            node.add(self.exp())
            return node

        left = self.exp()
        node.add(left)
        lop_tokens = {"EQ", "NE", "LT", "LE", "GT", "GE"}
        if self.current_token and self.current_token.token_code in lop_tokens:
            op_tok = self.current_token
            self.advance()
            node.add(ASTNode("RelOp", token=op_tok, value=op_tok.value))
            node.add(self.exp())
        else:
            self.error("期望关系运算符 (=, <>, <, <=, >, >=)")
            self.sync_to({"ID", "NUM", "LPAREN", "PLUS", "MINUS", "THEN", "DO", "SEMICOLON", "END", "EOF"})
        return node

    # 解析算术表达式：<exp> → [+|-] <term> { (+|-) <term> }
    def exp(self) -> Optional[ASTNode]:
        node = ASTNode("Exp")
        if self.current_token and self.current_token.token_code in {"PLUS", "MINUS"}:
            sign = self.current_token
            self.advance()
            node.add(ASTNode("Sign", token=sign, value=sign.value))

        node.add(self.term())
        while self.current_token and self.current_token.token_code in {"PLUS", "MINUS"}:
            op = self.current_token
            self.advance()
            node.add(ASTNode("AddOp", token=op, value=op.value))
            node.add(self.term())
        return node

    # 解析项：<term> → <factor> { (*|/) <factor> }
    def term(self) -> Optional[ASTNode]:
        node = ASTNode("Term")
        node.add(self.factor())
        while self.current_token and self.current_token.token_code in {"MUL", "DIV"}:
            op = self.current_token
            self.advance()
            node.add(ASTNode("MulOp", token=op, value=op.value))
            node.add(self.factor())
        return node

    # 解析因子：标识符、整数或括号表达式
    def factor(self) -> Optional[ASTNode]:
        if not self.current_token:
            self.error("期望因子但到达文件末尾")
            return ASTNode("FactorError")

        tk = self.current_token.token_code
        if tk == "ID":
            t = self.current_token
            self.advance()
            return ASTNode("Id", token=t, value=t.value)

        if tk == "NUM":
            t = self.current_token
            self.advance()
            return ASTNode("Int", token=t, value=t.value)

        if tk == "LPAREN":
            l = self.current_token
            self.advance()
            inner = self.exp()
            self.expect("RPAREN", "表达式后应跟右括号 ')'")
            return ASTNode("Paren", token=l).add(inner)

        self.error(f"期望因子(标识符、整数或左括号)，但发现 '{self.current_token.value}'")
        self.sync_to_factor_end()
        return ASTNode("FactorError")

    # 同步到语句结束标记：分号、end、else、do、then、句号或文件结束
    def sync_to_statement_end(self) -> None:
        self.sync_to({"SEMICOLON", "END", "ELSE", "DO", "THEN", "PERIOD", "EOF"})

    # 同步到语句开始标记：标识符、if、while、call、read、write、begin或文件结束
    def sync_to_statement_start(self) -> None:
        self.sync_to({"ID", "IF", "WHILE", "CALL", "READ", "WRITE", "BEGIN", "EOF"})

    # 同步到因子结束标记：乘法运算符、加法运算符、分号、括号等
    def sync_to_factor_end(self) -> None:
        self.sync_to({"MUL", "DIV", "PLUS", "MINUS", "SEMICOLON", "END", "RPAREN",
                      "COMMA", "EQ", "NE", "LT", "LE", "GT", "GE", "THEN", "DO", "PERIOD", "EOF"})



# 单遍分析入口函数：接收源代码字符串，返回AST、符号表和错误列表
def analyze_onepass(source_code: str) -> Tuple[Optional[ASTNode], SymbolTable, List[SyntaxErrorInfo]]:
    analyzer = LexicalAnalyzer(source_code)
    tokens = analyzer.analyze()
    if analyzer.has_errors():
        raise RuntimeError("Lexical errors exist; please fix lexical errors first.")
    parser = PL0OnePassParser(tokens)
    return parser.parse()