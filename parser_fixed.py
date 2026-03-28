"""
PL/0 语法分析器
"""

from typing import List, Optional, Tuple, Set
from lexical_analysis import LexicalAnalyzer, Token


class SyntaxErrorInfo:
    """语法错误信息类"""

    def __init__(self, line: int, column: int, token_value: str, message: str):
        self.line = line
        self.column = column
        self.token_value = token_value
        self.message = message

    def __str__(self):
        if self.line == 0 and self.column == 0:
            location = "文件末尾"
        else:
            location = f"第{self.line}行, 第{self.column}列"
        return f"{location}: {self.message} (当前词素: '{self.token_value}')"


class PL0SyntaxAnalyzer:
    """PL/0语法分析器"""

    def __init__(self, tokens: List[Token]):
        self.tokens = tokens
        self.current_pos = 0
        self.current_token: Optional[Token] = None
        self.errors: List[SyntaxErrorInfo] = []
        if tokens:
            self.current_token = tokens[0]

    def advance(self) -> None:
        """移动到下一个Token"""
        self.current_pos += 1
        if self.current_pos < len(self.tokens):
            self.current_token = self.tokens[self.current_pos]
        else:
            self.current_token = None

    def match(self, token_code: str) -> bool:
        """检查当前Token是否匹配指定的Token类型，匹配则消耗"""
        if self.current_token and self.current_token.token_code == token_code:
            self.advance()
            return True
        return False

    def error(self, message: str, token: Optional[Token] = None) -> None:
        """记录语法错误"""
        if token is None:
            token = self.current_token

        if token:
            error_info = SyntaxErrorInfo(
                token.line,
                token.column,
                token.value,
                message
            )
        else:
            # EOF错误
            error_info = SyntaxErrorInfo(0, 0, "EOF", message)

        self.errors.append(error_info)

    def expect(self, token_code: str, message: str) -> bool:
        """期望匹配指定的Token类型，不匹配则报错并尝试恢复"""
        if self.match(token_code):
            return True

        # 匹配失败，报告错误
        if self.current_token:
            self.error(message, self.current_token)
        else:
            self.error(message)
        return False

    def sync_to(self, follow_set: Set[str]) -> None:
        """同步到follow_set中的某个token"""
        while self.current_token and self.current_token.token_code not in follow_set:
            self.advance()

    def has_errors(self) -> bool:
        """检查是否有语法错误"""
        return len(self.errors) > 0

    def print_errors(self) -> None:
        """打印所有语法错误"""
        if not self.errors:
            print("未发现语法错误。")
            return

        print(f"\n发现 {len(self.errors)} 个语法错误：")
        print("=" * 70)
        for i, error in enumerate(self.errors, 1):
            print(f"错误 {i}: {error}")
        print("=" * 70)

    def parse(self) -> bool:
        """执行语法分析，返回是否成功"""
        try:
            # 分析整个程序
            self.prog()

            # 检查是否消耗了所有token（除了EOF）
            if self.current_token and self.current_token.token_code != "EOF":
                self.error("程序结束后有多余内容")

            return not self.has_errors()
        except Exception as e:
            self.error(f"语法分析异常: {str(e)}")
            return False

    def prog(self) -> None:
        """<prog> → program <id>;<block>."""
        print("分析程序结构: <prog> → program <id>;<block>.")

        # program关键字
        if not self.expect("PROGRAM", "程序应以 'program' 关键字开始"):
            # 尝试同步到ID
            self.sync_to({"ID", "EOF"})

        # 程序名
        if not self.expect("ID", "程序名应为标识符"):
            # 尝试同步到SEMICOLON
            self.sync_to({"SEMICOLON", "EOF"})

        # 分号
        if not self.expect("SEMICOLON", "程序名后应跟分号 ';'"):
            # 即使缺少分号，也尝试继续分析block
            # 同步到block的开始
            self.sync_to({"CONST", "VAR", "PROCEDURE", "BEGIN", "EOF"})

        # 程序块
        self.block()

        # 程序结束句号
        if not self.match("PERIOD"):
            # 报错（用当前token或EOF定位）
            self.error("程序应以句号 '.' 结束")
            # 尝试同步到PERIOD或EOF，避免后续“程序结束后有多余内容”重复报错
            self.sync_to({"PERIOD", "EOF"})
            if self.current_token and self.current_token.token_code == "PERIOD":
                self.advance()

    def block(self) -> None:
        """<block> → [<condecl>][<vardecl>][<proc>]<body>"""
        print("分析程序块: <block> → [<condecl>][<vardecl>][<proc>]<body>")

        # 可选的常量声明
        if self.current_token and self.current_token.token_code == "CONST":
            self.condecl()

        # 可选的变量声明
        if self.current_token and self.current_token.token_code == "VAR":
            self.vardecl()

        # 可选的过程声明
        # 按给定BNF: <proc> → procedure ... ; <block> { ; <proc> }，即过程声明之间用分号分隔，最后一个过程体后不一定再跟分号
        if self.current_token and self.current_token.token_code == "PROCEDURE":
            self.proc()
            while self.current_token and self.current_token.token_code == "SEMICOLON":
                # 只有在分号后面确实还是procedure时，才把它当作“并列过程分隔符”
                next_pos = self.current_pos + 1
                next_code = self.tokens[next_pos].token_code if next_pos < len(self.tokens) else None
                if next_code == "PROCEDURE":
                    self.advance()  # 吃掉分号
                    self.proc()
                else:
                    break
        # 在解析body之前，允许并跳过多余的分号（比如过程体 end; 之后）
        while self.current_token and self.current_token.token_code == "SEMICOLON":
              self.advance()

        # 必需的复合语句
        self.body()


    def condecl(self) -> None:
        """<condecl> → const <const> {,<const>};"""
        print("分析常量声明: <condecl> → const <const> {,<const>};")

        # const关键字
        if not self.expect("CONST", "常量声明应以 'const' 关键字开始"):
            return

        # 第一个常量定义
        self.const_def()

        # 更多常量定义（用逗号分隔）
        while self.current_token and self.current_token.token_code == "COMMA":
            self.advance()  # 跳过逗号
            self.const_def()

        # 分号
        if not self.expect("SEMICOLON", "常量声明后应跟分号 ';'"):
            # 同步到下一个可能的结构
            self.sync_to({"VAR", "PROCEDURE", "BEGIN", "EOF"})

    def const_def(self) -> None:
        """<const> → <id>:=<integer>"""
        print("分析常量定义: <const> → <id>:=<integer>")

        # 常量名
        if not self.expect("ID", "常量名应为标识符"):
            # 同步到':='或声明/分隔符
            self.sync_to({"ASSIGN", "COMMA", "SEMICOLON", "VAR", "PROCEDURE", "BEGIN", "EOF"})
            return

        # 赋值运算符
        if not self.expect("ASSIGN", "常量定义应使用 ':=' 运算符"):
            # 同步到NUM或声明/分隔符（避免吞掉后续的var/procedure/begin）
            self.sync_to({"NUM", "COMMA", "SEMICOLON", "VAR", "PROCEDURE", "BEGIN", "EOF"})
            return

        # 常量值（整数）
        if not self.expect("NUM", "常量值应为整数"):
            # 同步到下一项或声明开始（避免把var当成下一条常量定义的内容）
            self.sync_to({"COMMA", "SEMICOLON", "VAR", "PROCEDURE", "BEGIN", "EOF"})

    def vardecl(self) -> None:
        """<vardecl> → var <id> {,<id>};"""
        print("分析变量声明: <vardecl> → var <id> {,<id>};")

        # var关键字
        if not self.expect("VAR", "变量声明应以 'var' 关键字开始"):
            return

        # 第一个变量名
        if not self.expect("ID", "变量名应为标识符"):
            # 同步到下一项或声明开始（避免把var当成下一条常量定义的内容）
            self.sync_to({"COMMA", "SEMICOLON", "VAR", "PROCEDURE", "BEGIN", "EOF"})
            return

        # 更多变量名（用逗号分隔）
        while self.current_token and self.current_token.token_code == "COMMA":
            self.advance()  # 跳过逗号
            if not self.expect("ID", "变量名应为标识符"):
                self.sync_to({"COMMA", "SEMICOLON", "EOF"})
                return

        # 分号
        if not self.expect("SEMICOLON", "变量声明后应跟分号 ';'"):
            # 同步到下一个可能的结构
            self.sync_to({"PROCEDURE", "BEGIN", "EOF"})

    def proc(self) -> None:
        """<proc> → procedure <id> [ ( <id> {, <id>} ) ] ; <block> ;"""
        print("分析过程声明: <proc> → procedure <id> [ ( <id> {, <id>} ) ] ; <block> ;")

        # procedure关键字
        if not self.expect("PROCEDURE", "过程声明应以 'procedure' 关键字开始"):
            return

        # 过程名
        if not self.expect("ID", "过程名应为标识符"):
            # 同步到分号或过程体开始
            self.sync_to({"SEMICOLON", "CONST", "VAR", "PROCEDURE", "BEGIN", "EOF"})
            return

        # ===== 可选形参表： ( id {,id} ) =====
        if self.current_token and self.current_token.token_code == "LPAREN":
            self.advance()  # 跳过 '('

            # 允许空形参表：procedure p();
            if self.current_token and self.current_token.token_code != "RPAREN":
                if not self.expect("ID", "过程形参应为标识符"):
                    self.sync_to({"COMMA", "RPAREN", "SEMICOLON", "EOF"})
                while self.current_token and self.current_token.token_code == "COMMA":
                    self.advance()
                    if not self.expect("ID", "过程形参应为标识符"):
                        self.sync_to({"COMMA", "RPAREN", "SEMICOLON", "EOF"})
                        break

            if not self.expect("RPAREN", "过程形参表应以右括号 ')' 结束"):
                self.sync_to({"SEMICOLON", "CONST", "VAR", "PROCEDURE", "BEGIN", "EOF"})

        # 分号（过程头结束）
        if not self.expect("SEMICOLON", "过程名后应跟分号 ';'"):
            # 同步到block的开始
            self.sync_to({"CONST", "VAR", "PROCEDURE", "BEGIN", "EOF"})

        # 过程体（block）
        self.block()
        # 过程体结束后的分号：可选吃掉（兼容 end;）
        if self.current_token and self.current_token.token_code == "SEMICOLON":
            self.advance()

    def body(self) -> None:
        """<body> → begin <statement> {;<statement>} end"""
        print("分析复合语句: <body> → begin <statement> {;<statement>} end")

        # ① 先吞掉 begin 前的多余分号（防止 end; begin 这种把 ';' 留到了这里）
        while self.current_token and self.current_token.token_code == "SEMICOLON":
            self.advance()

        # ② 如果还不是 BEGIN，就不要直接 return：同步到 BEGIN 或者能安全退出的位置
        if not self.match("BEGIN"):
            self.error("复合语句应以 'begin' 关键字开始")
            self.sync_to({"BEGIN", "END", "SEMICOLON", "PERIOD", "EOF"})
            # 再尝试一次
            while self.current_token and self.current_token.token_code == "SEMICOLON":
                self.advance()
            if not self.match("BEGIN"):
                return

        # 第一个语句
        self.statement()

        # 语句开始符集合（用于判断是否缺少分号）
        stmt_start = {"ID", "IF", "WHILE", "CALL", "READ", "WRITE", "BEGIN"}

        # 更多语句：正常情况用分号分隔；如果检测到缺少分号，也尽量恢复并继续分析
        while self.current_token:
            if self.current_token.token_code == "SEMICOLON":
                self.advance()  # 跳过分号

                # 检查是否是end（允许空语句）
                if self.current_token and self.current_token.token_code == "END":
                    break

                self.statement()
                continue

            # 如果下一个token看起来是另一条语句的开始，但没有分号，就报告缺少分号并继续
            if self.current_token.token_code in stmt_start:
                self.error("语句之间缺少分号 ';'")
                self.statement()
                continue

            break

        # end关键字
        if not self.expect("END", "复合语句应以 'end' 关键字结束"):
            # 同步到下一个可能的结构
            self.sync_to({"SEMICOLON", "PERIOD", "EOF"})

    def statement(self) -> None:
        """<statement> → <id>:=<exp>
                     | if <lexp> then <statement> [else <statement>]
                     | while <lexp> do <statement>
                     | call <id>
                     | read (<id>{,<id>})
                     | write (<exp>{,<exp>})
                     | <body>"""

        if not self.current_token:
            self.error("期望语句但到达文件末尾")
            return

        token_code = self.current_token.token_code

        if token_code == "ID":
            # 赋值语句
            print("分析赋值语句: <id>:=<exp>")
            self.advance()  # 跳过标识符

            if not self.expect("ASSIGN", "赋值语句应使用 ':=' 运算符"):
                # 同步到表达式开始
                self.sync_to({"ID", "NUM", "LPAREN", "PLUS", "MINUS",
                             "SEMICOLON", "END", "ELSE", "DO", "THEN", "EOF"})
                return

            self.exp()

        elif token_code == "IF":
            # 条件语句
            print("分析条件语句: if <lexp> then <statement> [else <statement>]")
            self.advance()  # 跳过if

            self.lexp()

            if not self.expect("THEN", "if语句的条件后应跟 'then' 关键字"):
                # 同步到语句开始
                self.sync_to_statement_start()
                return

            self.statement()

            # 可选的else分支
            if self.current_token and self.current_token.token_code == "ELSE":
                self.advance()  # 跳过else
                self.statement()

        elif token_code == "WHILE":
            # 循环语句
            print("分析循环语句: while <lexp> do <statement>")
            self.advance()  # 跳过while

            self.lexp()

            if not self.expect("DO", "while语句的条件后应跟 'do' 关键字"):
                # 同步到语句开始
                self.sync_to_statement_start()
                return

            self.statement()

        elif token_code == "CALL":
            # 过程调用
            print("分析过程调用: call <id> [ ( <exp> {, <exp>} ) ]")
            self.advance()  # 跳过call

            if not self.expect("ID", "call语句后应跟过程名"):
                # 同步到语句结束
                self.sync_to_statement_end()
                return

            # 可选实参表： ( <exp> {, <exp>} )
            if self.current_token and self.current_token.token_code == "LPAREN":
                self.advance()  # 跳过 '('

                # 允许空实参表：call p();
                if self.current_token and self.current_token.token_code != "RPAREN":
                    self.exp()
                    while self.current_token and self.current_token.token_code == "COMMA":
                        self.advance()
                        self.exp()

                if not self.expect("RPAREN", "call语句实参表应以右括号 ')' 结束"):
                    self.sync_to_statement_end()

        elif token_code == "READ":
            # 读语句
            print("分析读语句: read (<id>{,<id>})")
            self.advance()  # 跳过read

            if not self.expect("LPAREN", "read语句后应跟左括号 '('"):
                # 同步到ID或右括号
                self.sync_to({"ID", "RPAREN", "EOF"})
                return

            # 第一个标识符
            if not self.expect("ID", "read语句中期望标识符"):
                # 同步到逗号或右括号
                self.sync_to({"COMMA", "RPAREN", "EOF"})
                return

            # 更多标识符（用逗号分隔）
            while self.current_token and self.current_token.token_code == "COMMA":
                self.advance()  # 跳过逗号
                if not self.expect("ID", "read语句中期望标识符"):
                    self.sync_to({"COMMA", "RPAREN", "EOF"})
                    return

            if not self.expect("RPAREN", "read语句后应跟右括号 ')'"):
                # 同步到语句结束
                self.sync_to_statement_end()

        elif token_code == "WRITE":
            # 写语句
            print("分析写语句: write (<exp>{,<exp>})")
            self.advance()  # 跳过write

            if not self.expect("LPAREN", "write语句后应跟左括号 '('"):
                # 同步到表达式开始
                self.sync_to_exp_start()
                return

            # 第一个表达式
            self.exp()

            # 更多表达式（用逗号分隔）
            while self.current_token and self.current_token.token_code == "COMMA":
                self.advance()  # 跳过逗号
                self.exp()

            if not self.expect("RPAREN", "write语句后应跟右括号 ')'"):
                # 同步到语句结束
                self.sync_to_statement_end()

        elif token_code == "BEGIN":
            # 复合语句
            self.body()

        else:
            self.error(f"期望语句，但发现 '{self.current_token.value}'")
            # 同步到语句结束
            self.sync_to_statement_end()

    def lexp(self) -> None:
        """<lexp> → <exp> <lop> <exp> | odd <exp>"""
        print("分析条件表达式: <lexp> → <exp> <lop> <exp> | odd <exp>")

        if self.current_token and self.current_token.token_code == "ODD":
            # odd <exp>
            self.advance()  # 跳过odd
            self.exp()
        else:
            # <exp> <lop> <exp>
            self.exp()

            # 检查关系运算符
            lop_tokens = {"EQ", "NE", "LT", "LE", "GT", "GE"}
            if self.current_token and self.current_token.token_code in lop_tokens:
                self.advance()  # 跳过关系运算符
                self.exp()
            else:
                self.error("期望关系运算符 (=, <>, <, <=, >, >=)")
                # 同步到表达式开始或语句结束
                self.sync_to({"ID", "NUM", "LPAREN", "PLUS", "MINUS",
                             "THEN", "DO", "SEMICOLON", "END", "EOF"})

    def exp(self) -> None:
        """<exp> → [+|-] <term> {<aop> <term>}"""
        print("分析表达式: <exp> → [+|-] <term> {<aop> <term>}")

        # 可选的正负号
        if self.current_token and self.current_token.token_code in ["PLUS", "MINUS"]:
            self.advance()  # 跳过正负号

        # 第一个项
        self.term()

        # 更多项（用加法运算符连接）
        while self.current_token and self.current_token.token_code in ["PLUS", "MINUS"]:
            self.advance()  # 跳过加法运算符
            self.term()

    def term(self) -> None:
        """<term> → <factor> {<mop> <factor>}"""
        print("分析项: <term> → <factor> {<mop> <factor>}")

        # 第一个因子
        self.factor()

        # 更多因子（用乘法运算符连接）
        while self.current_token and self.current_token.token_code in ["MUL", "DIV"]:
            self.advance()  # 跳过乘法运算符
            self.factor()

    def factor(self) -> None:
        """<factor> → <id> | <integer> | (<exp>)"""
        print("分析因子: <factor> → <id> | <integer> | (<exp>)")

        if not self.current_token:
            self.error("期望因子但到达文件末尾")
            return

        token_code = self.current_token.token_code

        if token_code == "ID":
            self.advance()  # 跳过标识符
        elif token_code == "NUM":
            self.advance()  # 跳过整数
        elif token_code == "LPAREN":
            self.advance()  # 跳过左括号
            self.exp()  # 分析括号内的表达式
            # 匹配右括号
            if not self.expect("RPAREN", "因子中的左括号未找到对应的右括号 ')'"):
                self.sync_to({"MUL", "DIV", "PLUS", "MINUS", "EQ", "NE", "LT", "LE", "GT", "GE", "RPAREN", "SEMICOLON", "END", "EOF"})
        else:
            self.error(f"期望因子（标识符、整数或左括号），但发现 '{self.current_token.value}'")
            self.sync_to({"MUL", "DIV", "PLUS", "MINUS", "EQ", "NE", "LT", "LE", "GT", "GE", "RPAREN", "SEMICOLON", "END", "EOF"})


    def sync_to_statement_end(self) -> None:
        """跳转到语句结束的位置"""
        self.sync_to({"SEMICOLON", "END", "ELSE", "DO", "THEN", "PERIOD", "EOF"})

    def sync_to_statement_start(self) -> None:
        """跳转到语句开始的位置"""
        self.sync_to({"ID", "IF", "WHILE", "CALL", "READ", "WRITE", "BEGIN", "EOF"})

    def sync_to_exp_start(self) -> None:
        """跳转到表达式开始的位置"""
        self.sync_to({"ID", "NUM", "LPAREN", "PLUS", "MINUS", "EOF"})

    def sync_to_factor_end(self) -> None:
        """跳转到因子结束的位置"""
        self.sync_to({"MUL", "DIV", "PLUS", "MINUS", "SEMICOLON", "END", "RPAREN",
                     "COMMA", "EQ", "NE", "LT", "LE", "GT", "GE", "THEN", "DO", "PERIOD", "EOF"})

    def sync_to_statement_start(self) -> None:
            """同步到语句开始的token集合"""
            stmt_start = {"ID", "IF", "WHILE", "CALL", "READ", "WRITE", "BEGIN", "EOF"}
            self.sync_to(stmt_start)


def analyze_pl0_code(source_code: str) -> Tuple[bool, List[SyntaxErrorInfo]]:
    """
    分析PL/0源代码
    返回: (是否成功, 错误列表)
    """
    print("\n" + "=" * 70)
    print("词法分析结果：")
    print("=" * 70)

    # 1. 词法分析
    analyzer = LexicalAnalyzer(source_code)
    tokens = analyzer.analyze()
    analyzer.print_tokens()

    # 如果有词法错误，直接返回
    if analyzer.has_errors():
        print("\n" + "=" * 70)
        print("存在词法错误，跳过语法分析。")
        print("=" * 70)
        analyzer.print_errors()
        return False, []

    print("\n" + "=" * 70)
    print("开始语法分析...")
    print("=" * 70)

    # 2. 语法分析
    syntax_analyzer = PL0SyntaxAnalyzer(tokens)
    success = syntax_analyzer.parse()

    # 打印语法错误（如果有）
    if syntax_analyzer.has_errors():
        syntax_analyzer.print_errors()
    else:
        print("\n语法分析成功，未发现语法错误。")

    return success, syntax_analyzer.errors

