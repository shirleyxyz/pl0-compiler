"""
PL/0 语言词法分析器
识别关键字、标识符、整数、运算符和分隔符
"""

import re
from enum import Enum
from typing import List, Tuple, Optional


class TokenType(Enum):
    """Token类型枚举"""
    # 关键字
    PROGRAM = "KEYWORD"
    CONST = "KEYWORD"
    VAR = "KEYWORD"
    PROCEDURE = "KEYWORD"
    BEGIN = "KEYWORD"
    END = "KEYWORD"
    IF = "KEYWORD"
    THEN = "KEYWORD"
    ELSE = "KEYWORD"
    WHILE = "KEYWORD"
    DO = "KEYWORD"
    CALL = "KEYWORD"
    READ = "KEYWORD"
    WRITE = "KEYWORD"
    ODD = "KEYWORD"
    
    # 标识符和整数
    IDENTIFIER = "IDENTIFIER"
    INTEGER = "INTEGER"
    
    # 运算符
    ASSIGN = "OPERATOR"      # :=
    EQ = "OPERATOR"          # =
    NE = "OPERATOR"          # <>
    LT = "OPERATOR"          # <
    LE = "OPERATOR"          # <=
    GT = "OPERATOR"          # >
    GE = "OPERATOR"          # >=
    PLUS = "OPERATOR"        # +
    MINUS = "OPERATOR"       # -
    MUL = "OPERATOR"         # *
    DIV = "OPERATOR"         # /
    
    # 分隔符
    SEMICOLON = "DELIMITER"  # ;
    COMMA = "DELIMITER"      # ,
    LPAREN = "DELIMITER"     # (
    RPAREN = "DELIMITER"     # )
    PERIOD = "DELIMITER"     # .
    
    # 特殊
    EOF = "EOF"


class LexicalError:
    """词法错误类"""
    def __init__(self, line: int, column: int, error_type: str, message: str, char: str = ""):
        self.line = line
        self.column = column
        self.error_type = error_type
        self.message = message
        self.char = char
    
    def __str__(self):
        if self.char:
            return f"第{self.line}行, 第{self.column}列: [{self.error_type}] {self.message} (字符: '{self.char}')"
        else:
            return f"第{self.line}行, 第{self.column}列: [{self.error_type}] {self.message}"
    
    def __repr__(self):
        return self.__str__()


class Token:
    """Token类，表示一个词法单元"""
    def __init__(self, line: int, column: int, value: str, token_type: TokenType, token_code: str):
        self.line = line
        self.column = column
        self.value = value
        self.type = token_type
        self.token_code = token_code
    
    def get_internal_code(self) -> int:
        """获取Token内部码"""
        # 直接访问LexicalAnalyzer的类变量
        return LexicalAnalyzer.TOKEN_CODE_TO_ID.get(self.token_code, -1)
    
    def get_category(self) -> str:
        """获取Token类别（大类）"""
        if self.type == TokenType.EOF:
            return "EOF"
        # 增加None判断，避免报错
        if self.type is None:
            return "ERROR_CATEGORY"
        return self.type.value
    
    def __repr__(self):
        # 格式：行号  列号  Token类型  词素  内部码  类别
        # Token类型 = token_code（如PROGRAM, CONST, VAR等）
        # 内部码 = 编号（如1, 2, 16等）
        # 类别 = type.value（如KEYWORD, IDENTIFIER等）
        internal_code = self.get_internal_code()
        category = self.get_category()
        return f"{self.line:4d}  {self.column:4d}  {self.token_code:12s}  {self.value:12s}  {internal_code:4d}  {category:12s}"
    
    def __str__(self):
        # 格式：行号  列号  Token类型  词素  内部码  类别
        internal_code = self.get_internal_code()
        category = self.get_category()
        return f"{self.line:4d}  {self.column:4d}  {self.token_code:12s}  {self.value:12s}  {internal_code:4d}  {category:12s}"


class LexicalAnalyzer:
    """PL/0 词法分析器"""
    
    # Token内部码映射（token_code -> 内部码编号）
    TOKEN_CODE_TO_ID = {
        # 关键字 (1-15)
        'PROGRAM': 1,
        'CONST': 2,
        'VAR': 3,
        'PROCEDURE': 4,
        'BEGIN': 5,
        'END': 6,
        'IF': 7,
        'THEN': 8,
        'ELSE': 9,
        'WHILE': 10,
        'DO': 11,
        'CALL': 12,
        'READ': 13,
        'WRITE': 14,
        'ODD': 15,
        # 标识符和整数 (16-17)
        'ID': 16,
        'NUM': 17,
        # 运算符 (18-28)
        'ASSIGN': 18,    # :=
        'EQ': 19,        # =
        'NE': 20,        # <>
        'LT': 21,        # <
        'LE': 22,        # <=
        'GT': 23,        # >
        'GE': 24,        # >=
        'PLUS': 25,      # +
        'MINUS': 26,     # -
        'MUL': 27,       # *
        'DIV': 28,       # /
        # 分隔符 (29-33)
        'SEMICOLON': 29,  # ;
        'COMMA': 30,      # ,
        'LPAREN': 31,     # (
        'RPAREN': 32,     # )
        'PERIOD': 33,     # .
        # 特殊 (0)
        'EOF': 0,
        # 错误标记
        'ERROR': -1,
        'UNKNOWN': -1,
    }
    
    # 关键字字典：映射到TokenType（用于类别）
    KEYWORDS = {
        'program': TokenType.PROGRAM,
        'const': TokenType.CONST,
        'var': TokenType.VAR,
        'procedure': TokenType.PROCEDURE,
        'begin': TokenType.BEGIN,
        'end': TokenType.END,
        'if': TokenType.IF,
        'then': TokenType.THEN,
        'else': TokenType.ELSE,
        'while': TokenType.WHILE,
        'do': TokenType.DO,
        'call': TokenType.CALL,
        'read': TokenType.READ,
        'write': TokenType.WRITE,
        'odd': TokenType.ODD,
    }
    
    # 关键字到token_code的映射（用于Token类型列）
    KEYWORD_TO_TOKEN_CODE = {
        'program': 'PROGRAM',
        'const': 'CONST',
        'var': 'VAR',
        'procedure': 'PROCEDURE',
        'begin': 'BEGIN',
        'end': 'END',
        'if': 'IF',
        'then': 'THEN',
        'else': 'ELSE',
        'while': 'WHILE',
        'do': 'DO',
        'call': 'CALL',
        'read': 'READ',
        'write': 'WRITE',
        'odd': 'ODD',
    }
    
    def __init__(self, source_code: str):
        self.source_code = source_code
        self.current_pos = 0
        self.line = 1
        self.column = 1
        self.tokens: List[Token] = []
        self.errors: List[LexicalError] = []
    
    def get_char(self) -> Optional[str]:
        """获取当前字符并移动指针"""
        if self.current_pos >= len(self.source_code):
            return None
        char = self.source_code[self.current_pos]
        self.current_pos += 1
        if char == '\n':
            self.line += 1
            self.column = 1
        else:
            self.column += 1
        return char
    
    def peek_char(self) -> Optional[str]:
        """查看当前字符但不移动指针"""
        if self.current_pos >= len(self.source_code):
            return None
        return self.source_code[self.current_pos]
    
    def skip_whitespace(self):
        """跳过空白字符"""
        while self.current_pos < len(self.source_code):
            char = self.source_code[self.current_pos]
            if char in [' ', '\t', '\r']:
                self.current_pos += 1
                self.column += 1
            elif char == '\n':
                self.current_pos += 1
                self.line += 1
                self.column = 1
            else:
                break
    
    def skip_comment(self) -> bool:
        """跳过注释，支持 { ... } 和 (* ... *) 两种格式
        返回True表示跳过了注释，False表示不是注释"""
        char = self.peek_char()
        
        if char == '{':
            # 花括号注释 { ... }
            comment_start_line = self.line
            comment_start_column = self.column
            self.get_char()  # 跳过 {
            
            # 跳过直到找到 }
            found_end = False
            while self.current_pos < len(self.source_code):
                char = self.get_char()
                if char is None:
                    break
                if char == '}':
                    found_end = True
                    break
            
            if not found_end:
                # 未闭合的注释
                self.report_error("未闭合的注释", "花括号注释未闭合，缺少结束标记 '}'", '{', comment_start_line, comment_start_column)
            
            return True
            
        elif char == '(':
            # 可能是 (* ... *) 注释
            next_char = self.peek_char_offset(1)
            
            if next_char == '*':
                # 括号星号注释 (* ... *)
                comment_start_line = self.line
                comment_start_column = self.column
                self.get_char()  # 跳过 (
                self.get_char()  # 跳过 *
                
                # 跳过直到找到 *)
                found_end = False
                while self.current_pos < len(self.source_code):
                    char = self.get_char()
                    if char is None:
                        break
                    if char == '*' and self.peek_char() == ')':
                        self.get_char()  # 跳过 )
                        found_end = True
                        break
                
                if not found_end:
                    # 未闭合的注释
                    self.report_error("未闭合的注释", "括号星号注释未闭合，缺少结束标记 '*)'", '(*', comment_start_line, comment_start_column)
                
                return True
        
        return False

    def peek_char_offset(self, offset: int) -> Optional[str]:
        """查看指定偏移位置的字符但不移动指针"""
        pos = self.current_pos + offset
        if pos >= len(self.source_code):
            return None
        return self.source_code[pos]

    def report_error(self, error_type: str, message: str, char: str = "", line: int = None, column: int = None):
        """报告词法错误"""
        error_line = line if line is not None else self.line
        error_column = column if column is not None else self.column
        error = LexicalError(error_line, error_column, error_type, message, char)
        self.errors.append(error)


    def read_identifier_or_keyword(self) -> Token:
        """
        读取标识符或关键字：
        - 以字母开头，后跟字母或数字
        - 不允许下划线 _ 或其他特殊字符
        - 最大长度为10个字符
        如果遇到非法字符（如下划线、@等）则继续收集完整标识符后报错
        """
        start_line = self.line
        start_column = self.column
        value = ""
        has_error = False
        error_message = ""
        error_char = ""
        error_position = None
        
        # 读取第一个字符
        if self.current_pos >= len(self.source_code):
            return Token(start_line, start_column, "", TokenType.IDENTIFIER, "ID")
        
        first_char = self.source_code[self.current_pos]
        if first_char == '_':
            # 以下划线开头，这是非法标识符
            has_error = True
            error_char = '_'
            error_position = (start_line, start_column)
            error_message = f"标识符不能以下划线开头"
            value += first_char
            self.current_pos += 1
            self.column += 1
        elif first_char.isalpha():
            # 字母开头，正常情况
            value += first_char
            self.current_pos += 1
            self.column += 1
        else:
            # 不是字母也不是下划线，不应该到这里
            return Token(start_line, start_column, "", TokenType.IDENTIFIER, "ID")
        
        # 继续读取后续字符（包括非法字符），直到遇到真正的分隔符
        # 合法的分隔符：空白字符、运算符、分隔符
        legal_separators = [' ', '\t', '\n', '\r', ';', ',', '(', ')', '.', ':', '=', '<', '>', '+', '-', '*', '/']
        
        while self.current_pos < len(self.source_code):
            char = self.source_code[self.current_pos]
            
            # 如果遇到合法的分隔符，停止读取
            if char in legal_separators:
                break
            
            # 继续收集字符（包括非法字符）
            value += char
            self.current_pos += 1
            if char == '\n':
                self.line += 1
                self.column = 1
            else:
                self.column += 1
            
            # 检查是否包含非法字符
            if not has_error:
                if char == '_':
                    # 遇到下划线
                    has_error = True
                    error_char = '_'
                    error_position = (self.line, self.column - 1)
                    error_message = f"标识符中不允许使用下划线"
                elif not char.isalnum():
                    # 遇到其他非法字符（如@, #等）
                    has_error = True
                    error_char = char
                    error_position = (self.line, self.column - 1)
                    error_message = f"标识符中包含非法字符 '{char}'"
        
        # 如果有错误，报告错误
        if has_error and error_position:
            self.report_error("非法标识符", f"{error_message}: '{value}'", error_char, error_position[0], error_position[1])
            # 返回错误标记
            return Token(start_line, start_column, value, TokenType.IDENTIFIER, "ERROR")
        
        # 检查标识符长度（最大长度为10个字符）
        if len(value) > 10:
            self.report_error("标识符过长", f"标识符 '{value}' 长度超过10个字符，最大允许长度为10", value[0] if value else "", start_line, start_column)
        
        # 检查是否为关键字
        lower_value = value.lower()
        if lower_value in self.KEYWORDS:
            token_type = self.KEYWORDS[lower_value]  # 用于类别（KEYWORD）
            token_code = self.KEYWORD_TO_TOKEN_CODE[lower_value]  # 用于Token类型列（PROGRAM, CONST等）
        else:
            token_type = TokenType.IDENTIFIER
            token_code = "ID"
        
        return Token(start_line, start_column, value, token_type, token_code)

    def read_integer(self) -> Token:
        """读取整数：遇到小数点时继续读取后续数字，将整个"数字.数字"视为无效格式并标记为错误"""
        start_line = self.line
        start_column = self.column
        value = ""
        has_decimal = False  # 标记是否遇到小数点

        while self.current_pos < len(self.source_code):
            char = self.source_code[self.current_pos]

            if char.isdigit():
                value += char
                self.current_pos += 1
                self.column += 1

            elif char == '.':
                # 遇到小数点，标记并继续读取后续数字
                has_decimal = True
                value += char
                self.current_pos += 1
                self.column += 1

                # 继续读取小数点后的数字
                while self.current_pos < len(self.source_code):
                    next_char = self.source_code[self.current_pos]
                    if next_char.isdigit():
                        value += next_char
                        self.current_pos += 1
                        self.column += 1
                    else:
                        break  # 停止读取小数部分

            elif char.isalpha():
                # 数字中不能包含字母，这是错误
                error_line = self.line
                error_column = self.column
                invalid_part = ""
                while self.current_pos < len(self.source_code) and (
                        self.source_code[self.current_pos].isalnum() or self.source_code[self.current_pos] == '_'):
                    invalid_part += self.source_code[self.current_pos]
                    self.current_pos += 1
                    self.column += 1
                self.report_error("非法数字格式", f"数字后不能跟字母或标识符: {value}{invalid_part}", char, error_line,
                                  error_column)
                break

            else:
                # 遇到其他字符（如运算符、分隔符），停止读取
                break

        # 检查是否为空（理论上不应该发生）
        if not value:
            self.report_error("数字格式错误", "期望数字但未找到", "", start_line, start_column)
            value = "0"

        # 检查是否包含小数点（小数）
        if has_decimal:
            self.report_error("不支持小数", f"PL/0语言不支持小数，无效的数字格式: '{value}'", '.', start_line,
                              start_column)
            return Token(start_line, start_column, value, TokenType.INTEGER, "ERROR")  # 返回错误标记

        # 检查整数是否超出范围
        try:
            num_value = int(value)
            if num_value > 2147483647:
                self.report_error("整数溢出", f"整数 '{value}' 超出允许范围 (最大值为 2147483647)", value[0],
                                  start_line, start_column)
            elif num_value < -2147483648:
                self.report_error("整数溢出", f"整数 '{value}' 超出允许范围 (最小值为 -2147483648)", value[0],
                                  start_line, start_column)
        except ValueError:
            self.report_error("数字格式错误", f"无法解析为整数: '{value}'", value[0], start_line, start_column)

        return Token(start_line, start_column, value, TokenType.INTEGER, "NUM")
    
    def read_operator(self) -> Token:
        """读取运算符（完整实现）"""
        start_line = self.line
        start_column = self.column
        char = self.get_char()  # 已移动指针

        if char == ':':
            # 处理 :=
            if self.peek_char() == '=':
                self.get_char()  # 跳过 '='
                return Token(start_line, start_column, ':=', TokenType.ASSIGN, "ASSIGN")
            else:
                self.report_error("非法运算符", "冒号必须后跟等号组成 ':='")
                return Token(start_line, start_column, ':', None, "ERROR")
        elif char == '=':
            return Token(start_line, start_column, '=', TokenType.EQ, "EQ")
        elif char == '<':
            if self.peek_char() == '>':
                self.get_char()  # 跳过 '>'
                return Token(start_line, start_column, '<>', TokenType.NE, "NE")
            elif self.peek_char() == '=':
                self.get_char()  # 跳过 '='
                return Token(start_line, start_column, '<=', TokenType.LE, "LE")
            else:
                return Token(start_line, start_column, '<', TokenType.LT, "LT")
        elif char == '>':
            if self.peek_char() == '=':
                self.get_char()  # 跳过 '='
                return Token(start_line, start_column, '>=', TokenType.GE, "GE")
            else:
                return Token(start_line, start_column, '>', TokenType.GT, "GT")
        elif char == '+':
            return Token(start_line, start_column, '+', TokenType.PLUS, "PLUS")
        elif char == '-':
            return Token(start_line, start_column, '-', TokenType.MINUS, "MINUS")
        elif char == '*':
            return Token(start_line, start_column, '*', TokenType.MUL, "MUL")
        elif char == '/':
            return Token(start_line, start_column, '/', TokenType.DIV, "DIV")
        elif char == ';':
            return Token(start_line, start_column, ';', TokenType.SEMICOLON, "SEMICOLON")
        elif char == ',':
            return Token(start_line, start_column, ',', TokenType.COMMA, "COMMA")
        elif char == '(':
            return Token(start_line, start_column, '(', TokenType.LPAREN, "LPAREN")
        elif char == ')':
            return Token(start_line, start_column, ')', TokenType.RPAREN, "RPAREN")
        elif char == '.':
            return Token(start_line, start_column, '.', TokenType.PERIOD, "PERIOD")
        else:
            self.report_error("非法运算符", f"不识别的运算符 '{char}'", char)
            return Token(start_line, start_column, char, None, "ERROR")
    
    def read_delimiter(self) -> Token:
        """读取分隔符"""
        start_line = self.line
        start_column = self.column
        char = self.get_char()
        
        if char == ';':
            return Token(start_line, start_column, ';', TokenType.SEMICOLON, "SEMICOLON")
        elif char == ',':
            return Token(start_line, start_column, ',', TokenType.COMMA, "COMMA")
        elif char == '，':
            self.report_error("非法分隔符", "应使用英文逗号','而非中文逗号'，'", '，', start_line, start_column)
            return Token(start_line, start_column, '，', TokenType.COMMA, "COMMA")
        elif char == '(':
            return Token(start_line, start_column, '(', TokenType.LPAREN, "LPAREN")
        elif char == ')':
            return Token(start_line, start_column, ')', TokenType.RPAREN, "RPAREN")
        elif char == '.':
            return Token(start_line, start_column, '.', TokenType.PERIOD, "PERIOD")
        else:
            return Token(start_line, start_column, char, TokenType.SEMICOLON, "UNKNOWN")
    
    def analyze(self) -> List[Token]:
        """执行词法分析，返回Token列表"""
        self.tokens = []
        self.errors = []  # 初始化错误列表
        
        while self.current_pos < len(self.source_code):
            self.skip_whitespace()
            
            if self.current_pos >= len(self.source_code):
                break
            
            # 检查是否是注释（在跳过空白字符后立即检查）
            if self.skip_comment():
                continue  # 跳过注释内容，继续处理下一个字符
            
            char = self.peek_char()
            
            if char is None:
                break
            
            # 字母开头，可能是标识符或关键字
            if char.isalpha() or char == '_':
                token = self.read_identifier_or_keyword()
                self.tokens.append(token)
            
            # 数字开头，是整数
            elif char.isdigit():
                token = self.read_integer()
                self.tokens.append(token)
            
            # 运算符
            elif char in [':', '=', '<', '>', '+', '-', '*', '/']:
                token = self.read_operator()
                self.tokens.append(token)
            
            # 分隔符
            elif char in [';', ',', '(', ')', '.']:
                token = self.read_delimiter()
                self.tokens.append(token)
            
            # 其他字符（如中文字符，如中文逗号）
            elif char == '，':  # 中文逗号
                token = Token(self.line, self.column, '，', TokenType.COMMA, "COMMA")
                self.get_char()
                self.tokens.append(token)
            
            #未知字符，跳过或报错
            else:
                #记录错误但不跳过，让用户知道问题
                invalid_char = self.get_char()
                #检查是否是打印字符（ASCII 32-126）或常见的中文字符
                if ord(invalid_char) < 32 and invalid_char not in ['\n', '\r', '\t']:
                    self.report_error("非法控制字符", f"检测到非法的控制字符 (ASCII码: {ord(invalid_char)})，PL/0语言不支持此字符", invalid_char)
                elif invalid_char.isprintable() or ord(invalid_char) > 127:
                    self.report_error("非法字符", f"PL/0语言不支持的字符: '{invalid_char}'，请检查拼写或使用PL/0支持的字符集", invalid_char)
                #对于不可打印字符，也报告错误
                else:
                    self.report_error("非法控制字符", f"检测到非法的控制字符: {repr(invalid_char)}，PL/0语言不支持此字符", invalid_char)
        
        #添加EOF标记 (使用0,0作为EOF的位置)
        self.tokens.append(Token(0, 0, "EOF", TokenType.EOF, "EOF"))
        
        return self.tokens
    
    def print_tokens(self):
        """打印所有Token"""
        #打印表头：行号  列号  Token类型  词素  内部码  类别
        print(f"{'行号':<6}  {'列号':<6}  {'Token类型':<12}  {'词素':<12}  {'内部码':<6}  {'类别':<12}")
        print("-" * 70)
        for token in self.tokens:
            print(token)
    
    def print_errors(self):
        """打印所有词法错误"""
        if not self.errors:
            print("未发现词法错误。")
            return
        
        print(f"\n发现 {len(self.errors)} 个词法错误：")
        print("=" * 70)
        for i, error in enumerate(self.errors, 1):
            print(f"错误 {i}: {error}")
        print("=" * 70)

    def has_errors(self) -> bool:
        """检查是否有词法错误"""
        return len(self.errors) > 0

    def get_errors(self) -> List[LexicalError]:
        """获取所有错误列表"""
        return self.errors


def analyze_file(filename: str):
    """分析文件并返回LexicalAnalyzer对象"""
    #检查文件扩展名
    if not (filename.endswith('.pl0') or filename.endswith('.txt')):
        print(f"Warning: File '{filename}' doesn't have .pl0 or .txt extension")

    try:
        with open(filename, 'r', encoding='utf-8') as f:
            source_code = f.read()

        analyzer = LexicalAnalyzer(source_code)
        analyzer.analyze()
        return analyzer
    except FileNotFoundError:
        print(f"Error: File '{filename}' not found.")
        return None
    except UnicodeDecodeError:
        print(f"Error: Cannot decode file '{filename}' with UTF-8 encoding.")
        return None
    except Exception as e:
        print(f"Error: {e}")
        return None


def analyze_string(source_code: str) -> List[Token]:
    """分析字符串并返回Token列表"""
    analyzer = LexicalAnalyzer(source_code)
    tokens = analyzer.analyze()
    return tokens

