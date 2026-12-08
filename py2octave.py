#?-------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------
#?  py2octave : translates the user section of ScriptBody.py (Python) into Octave code for the standalone sweep script
#?-------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------
"""
Translate the user-editable section of ScriptBody.py into Octave, statement by statement, in the same order.

The section is parsed with Python's own parser (ast), so multi-line statements, nested blocks, local variables and
comments are all handled. The translated lines are placed in the main loop of the generated Octave sweep script, exactly
where simScript() runs them in Python: once per iteration.

What the Python names become in Octave:
    mdlVars['A']['B']           ->  simStruct.ModelVars.A.B
    mapVars[X1]                 ->  data(sim, 1)                       (NORMAL / PERMUTE sweeps, 2D data)
    mapVars[X1]       (WCA)     ->  data{sim}{1}                       (WCA sweeps, 3D data)
    mapVars[X1][2]    (WCA)     ->  data{sim}{1}(3)
    X1 ... X10                  ->  0 ... 9                            (Python indices; +1 is added where they index)
    iterNumber                  ->  (sim - 1)
    ResultsPath                 ->  CSV_PREFIX
    dp.<anything>               ->  its value, read from the Dependencies module when the script is generated
    module-level constants      ->  their value (NAME = <literal> at the top level of ScriptBody.py)
    local variables             ->  Octave variables (renamed py_<name> if they clash with the script's own names)

Supported: assignments (also a, b = ..., x += ..., chained a = b = ...), if / elif / else, for (range, enumerate, zip,
lists, dict.items()), while, break, continue, try / except, assert, raise, print, f-strings and %-formatting, lambdas,
one-line functions (def f(x): return ...), list comprehensions, list.append / extend, del, and the common math / numpy
functions. Python indexing (0-based, negative indices, slices) is converted to Octave indexing (1-based, end).

A statement that cannot be translated is not dropped silently: it is written as a comment marked NOT TRANSLATED in the
Octave script, and a warning naming its line is printed when the script is generated.
"""

import  ast
import  io
import  keyword
import  numbers
import  re
import  tokenize

#?-------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------
#?  Octave operator precedence (higher binds tighter)
#?-------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------
P_OROR, P_ANDAND, P_OR, P_AND, P_CMP, P_RANGE, P_ADD, P_MUL, P_UNARY, P_POW, P_ATOM = 10, 20, 25, 30, 40, 50, 60, 70, 80, 90, 100

#?  Names the generated Octave script itself uses: a user variable with one of these names is renamed py_<name>.
RESERVED = {
    'sim', 'data', 'simStruct', 'simStructs', 'baseStruct', 'mdl', 'mdl_name', 'scopes', 't', 'i', 'j', 'k', 'filename',
    'trace_name', 'out', 'n_failed', 'hold_traces', 'sweep_callback', 'initCmds', 'BASE_DIR', 'RESULTS_DIR', 'CSV_DIR',
    'CSV_PREFIX', 'HOLD_TRACES', 'CLEAR_TRACES', 'SAVE_TRACES', 'PARALLEL', 'scope_path', 'safe_scope_name', 'trace_file',
    'ans', 'pi', 'e', 'Inf', 'NaN', 'eps', 'true', 'false',
    # Octave keywords
    'end', 'function', 'endfunction', 'endif', 'endfor', 'endwhile', 'do', 'until', 'switch', 'case', 'otherwise',
    'end_try_catch', 'unwind_protect', 'unwind_protect_cleanup', 'end_unwind_protect', 'global', 'persistent', 'parfor',
    'endparfor', 'methods', 'properties', 'events', 'classdef', 'enumeration', 'elseif', 'catch', 'try', 'while', 'for',
    'if', 'else', 'break', 'continue', 'return',
}

#?  Python modules whose functions are translated, by the names they may be imported under.
MODULES = {'np': 'numpy', 'numpy': 'numpy', 'math': 'math', 'cmath': 'math'}

#?  Module constants
CONSTANTS = {'pi': 'pi', 'e': 'e', 'inf': 'Inf', 'Inf': 'Inf', 'nan': 'NaN', 'NaN': 'NaN', 'tau': '(2*pi)'}

#?  Functions that keep their arguments: python / numpy / math name -> Octave name
SAME_ARGS = {
    'abs': 'abs', 'fabs': 'abs', 'absolute': 'abs', 'sqrt': 'sqrt', 'exp': 'exp', 'log': 'log', 'log10': 'log10',
    'log2': 'log2', 'log1p': 'log1p', 'expm1': 'expm1', 'exp2': 'pow2', 'sin': 'sin', 'cos': 'cos', 'tan': 'tan',
    'asin': 'asin', 'acos': 'acos', 'atan': 'atan', 'arcsin': 'asin', 'arccos': 'acos', 'arctan': 'atan',
    'atan2': 'atan2', 'arctan2': 'atan2', 'sinh': 'sinh', 'cosh': 'cosh', 'tanh': 'tanh', 'asinh': 'asinh',
    'acosh': 'acosh', 'atanh': 'atanh', 'arcsinh': 'asinh', 'arccosh': 'acosh', 'arctanh': 'atanh',
    'floor': 'floor', 'ceil': 'ceil', 'trunc': 'fix', 'fix': 'fix', 'hypot': 'hypot', 'degrees': 'rad2deg',
    'rad2deg': 'rad2deg', 'radians': 'deg2rad', 'deg2rad': 'deg2rad', 'isnan': 'isnan', 'isinf': 'isinf',
    'isfinite': 'isfinite', 'sign': 'sign', 'mean': 'mean', 'median': 'median', 'prod': 'prod', 'cumsum': 'cumsum',
    'cumprod': 'cumprod', 'sort': 'sort', 'sorted': 'sort', 'diff': 'diff', 'real': 'real', 'imag': 'imag',
    'conj': 'conj', 'conjugate': 'conj', 'angle': 'angle', 'sum': 'sum', 'factorial': 'factorial', 'gcd': 'gcd',
    'lcm': 'lcm', 'maximum': 'max', 'minimum': 'min', 'amax': 'max', 'amin': 'min', 'any': 'any', 'all': 'all',
    'len': 'numel', 'size': 'numel', 'bool': 'logical', 'transpose': 'transpose', 'flip': 'fliplr', 'unique': 'unique',
    'array': None, 'asarray': None, 'list': None, 'tuple': None, 'float64': 'double',      # None -> the argument itself
}


class Untranslatable(Exception):
    """ Raised for a Python construct that has no Octave translation. """


class OExpr:
    """ A translated expression: its Octave code, the precedence of its outermost operator and what it holds if known. """

    def __init__(self, code, prec=P_ATOM, kind=None):
        self.code   = code      # Octave code
        self.prec   = prec      # Octave precedence of the outermost operator
        self.kind   = kind      # 'num', 'bool', 'str', 'cell', 'struct', 'func' or None (unknown)

    def at(self, prec):
        """ The code, in parentheses if its operator binds less tightly than prec. """
        return f'({self.code})' if self.prec < prec else self.code


def octave_str(s):
    """ A Python str as an Octave char array literal ('' inside quotes, newlines and tabs through char()). """
    parts   = re.split(r'([\n\t\r])', s)
    pieces  = []
    for p in parts:
        if   p == '\n'  : pieces.append('char(10)')
        elif p == '\t'  : pieces.append('char(9)')
        elif p == '\r'  : pieces.append('char(13)')
        elif p or len(parts) == 1:
            pieces.append("'" + p.replace("'", "''") + "'")
    return pieces[0] if len(pieces) == 1 else '[' + ', '.join(pieces) + ']'


def octave_literal(v):
    """
    A Python value (number, bool, str, None, list, tuple, dict, numpy array) as an Octave literal.

    Returns:
        (OExpr)
    """
    if v is None                        :   return OExpr('[]', kind='num')
    if isinstance(v, bool)              :   return OExpr('true' if v else 'false', kind='bool')
    if hasattr(v, 'tolist') and not isinstance(v, (str, bytes)):
        v = v.tolist()                                                                  # numpy array / numpy scalar
        if isinstance(v, bool)          :   return OExpr('true' if v else 'false', kind='bool')
    if isinstance(v, complex)           :   return OExpr(f'complex({octave_literal(v.real).code}, {octave_literal(v.imag).code})')
    if isinstance(v, numbers.Number):
        f = float(v)
        if f != f                       :   return OExpr('NaN', kind='num')
        if f in (float('inf'), -float('inf')):
            return OExpr('Inf' if f > 0 else '-Inf', P_ATOM if f > 0 else P_UNARY, 'num')
        code = repr(int(v)) if isinstance(v, numbers.Integral) else repr(f)
        return OExpr(code, P_UNARY if code.startswith('-') else P_ATOM, 'num')
    if isinstance(v, str)               :   return OExpr(octave_str(v), kind='str')
    if isinstance(v, dict):
        items = []
        for key, val in v.items():
            lit = octave_literal(val)
            items.append(f"'{key}', {{{lit.code}}}" if lit.kind == 'cell' else f"'{key}', {lit.code}")
        return OExpr(f"struct({', '.join(items)})" if items else 'struct()', kind='struct')
    if isinstance(v, (list, tuple)):
        if not v                        :   return OExpr('[]', kind='num')
        if all(isinstance(x, (list, tuple)) for x in v) and all(isinstance(y, numbers.Number) for x in v for y in x):
            return OExpr('[' + '; '.join(', '.join(octave_literal(y).code for y in x) for x in v) + ']', kind='num')
        if all(isinstance(x, numbers.Number) for x in v):
            return OExpr('[' + ', '.join(octave_literal(x).code for x in v) + ']', kind='num')
        return OExpr('{' + ', '.join(octave_literal(x).code for x in v) + '}', kind='cell')
    raise Untranslatable(f'value of type {type(v).__name__} has no Octave literal')


#?-------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------
#?  Translator
#?-------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------
class PyToOctave:
    """
    Translates the user section of ScriptBody.py into Octave code.

    Args:
        mapvars_dim         (int)               : 2 for NORMAL / PERMUTE sweeps (data is a matrix), 3 for WCA (cell of cells).
        dp_module           (module, optional)  : The Dependencies module; dp.<...> expressions are replaced by their value.
        module_constants    (dict, optional)    : Module-level constants of ScriptBody.py, replaced by their value.
        first_line          (int, optional)     : Line number of the section's first line in ScriptBody.py (for messages).
        indent              (str, optional)     : Indentation of one Octave block level.
    """

    def __init__(self, mapvars_dim=2, dp_module=None, module_constants=None, first_line=1, indent='    '):
        self.mapvars_dim        = mapvars_dim
        self.dp                 = dp_module
        self.module_constants   = dict(module_constants or {})
        self.line_offset        = first_line - 1
        self.indent_str         = indent
        self.warnings           = []

    #?-------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------
    #?  Entry point
    #?-------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------
    def translate(self, section):
        """
        Translate the user section.

        Args:
            section (str) : The Python code between the ScriptBody markers, with its original indentation.

        Returns:
            (list[str])   : The Octave lines, in order, without base indentation.
        """
        self.source             = self.dedent(section)
        self.lines              = []
        self.level              = 0
        self.counter            = 0
        self.kinds              = {}            # local variable -> kind of the value last assigned to it
        self.module_alias       = {}            # import alias -> module ('numpy' / 'math')
        self.from_imports       = {}            # name imported with from-import -> 'numpy.<name>' / 'math.<name>'
        self.funcs              = set()         # local functions (def f(x): return ... -> anonymous function)
        self.lambda_params      = []            # stack of anonymous-function parameter sets

        if not self.source.strip():
            return []

        try:
            tree = ast.parse(self.source)
        except SyntaxError as err:
            self.warn(err.lineno or 1, f'syntax error, the section was not translated : {err.msg}')
            return [f'% NOT TRANSLATED (syntax error in ScriptBody.py, line {(err.lineno or 1) + self.line_offset}) : {err.msg}']

        self.locals             = self.collect_locals(tree)
        self.comments           = self.collect_comments(self.source)
        self.comment_pos        = 0

        # Local variables keep their value from one Octave loop iteration to the next, while Python starts each simScript()
        # call afresh: clear them first so a variable assigned only under some condition never carries over.
        if self.locals:
            self.lines.append('clear ' + ' '.join(sorted(self.oname(n) for n in self.locals)) + ';')

        self.body(tree.body)
        self.flush_comments(10 ** 9)
        return self.lines

    #?-------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------
    #?  Source preparation
    #?-------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------
    @staticmethod
    def dedent(section):
        """
        Remove the common indentation of the code lines. Comment lines may be less indented than the code (Python allows
        it, textwrap.dedent would then leave the code indented): they are only stripped of what they have.
        """
        lines       = section.expandtabs(8).split('\n')
        code_lines  = [l for l in lines if l.strip() and not l.lstrip().startswith('#')]
        if not code_lines:
            return '\n'.join(l.strip() for l in lines)
        margin      = min(len(l) - len(l.lstrip()) for l in code_lines)
        out         = []
        for l in lines:
            lead = len(l) - len(l.lstrip())
            out.append(l[margin:] if lead >= margin else l.lstrip())
        return '\n'.join(out)

    @staticmethod
    def collect_locals(tree):
        """ Every name the section assigns to (its local variables). """
        comp_targets = set()
        for node in ast.walk(tree):
            if isinstance(node, (ast.ListComp, ast.GeneratorExp, ast.SetComp, ast.DictComp)):
                for gen in node.generators:
                    comp_targets.update(id(n) for n in ast.walk(gen.target))
        names = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Name) and isinstance(node.ctx, (ast.Store, ast.Del)) and id(node) not in comp_targets:
                names.add(node.id)
            elif isinstance(node, ast.FunctionDef):
                names.add(node.name)
            elif isinstance(node, ast.ExceptHandler) and node.name:
                names.add(node.name)
        return names

    @staticmethod
    def collect_comments(source):
        """ (line, text, full_line) for every comment, in order. """
        out = []
        try:
            for tok in tokenize.generate_tokens(io.StringIO(source).readline):
                if tok.type == tokenize.COMMENT:
                    full = tok.line[:tok.start[1]].strip() == ''
                    out.append((tok.start[0], tok.string, full))
        except (tokenize.TokenError, IndentationError, SyntaxError):
            pass
        return out

    @staticmethod
    def octave_comment(text):
        """ A Python comment as an Octave comment. """
        body = text[1:]
        com  = '%' + body
        if com.strip() in ('%{', '%}'):                 # alone on a line these open / close an Octave block comment
            com = '% ' + body
        return com

    def flush_comments(self, before_line):
        """ Emit the full-line comments that come before before_line and were not emitted yet. """
        while self.comment_pos < len(self.comments) and self.comments[self.comment_pos][0] < before_line:
            line, text, full = self.comments[self.comment_pos]
            if full:
                self.emit(self.octave_comment(text))
            self.comment_pos += 1

    def inline_comment(self, line):
        """ The comment written at the end of line, if any. """
        for l, text, full in self.comments:
            if l == line and not full:
                return self.octave_comment(text)
        return None

    #?-------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------
    #?  Helpers
    #?-------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------
    def emit(self, line):
        self.lines.append(self.indent_str * self.level + line)

    def warn(self, line, msg):
        text = f'ScriptBody.py line {line + self.line_offset} : {msg}'
        self.warnings.append(text)
        print(f'Warning (Python -> Octave) : {text}')

    def tmp(self, base='k'):
        """ A fresh name for a loop counter or temporary. """
        self.counter += 1
        return f'py__{base}{self.counter}'

    def oname(self, name):
        """ Octave name of a local variable. """
        if name in RESERVED or keyword.iskeyword(name) or not re.match(r'[A-Za-z]', name):
            return 'py_' + name.lstrip('_') if not name.startswith('py_') else 'py' + name
        return name

    def src(self, node):
        return ast.get_source_segment(self.source, node) or ast.unparse(node)

    def qualname(self, node):
        """ 'numpy.sqrt' / 'math.pi' for np.sqrt / math.pi (or names imported from them), else None. """
        if isinstance(node, ast.Name):
            if node.id in self.from_imports and node.id not in self.locals:
                return self.from_imports[node.id]
            return None
        if isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name):
            mod = self.module_alias.get(node.value.id) or (MODULES.get(node.value.id) if node.value.id not in self.locals else None)
            if mod:
                return f'{mod}.{node.attr}'
        return None

    @staticmethod
    def root_name(node):
        """ The name a chain of attributes / subscripts starts from (dp for dp.mdlVars['A'].x), else None. """
        while isinstance(node, (ast.Attribute, ast.Subscript)):
            node = node.value
        return node.id if isinstance(node, ast.Name) else None

    #?-------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------
    #?  Statements
    #?-------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------
    def body(self, stmts):
        for node in stmts:
            self.flush_comments(node.lineno)
            start   = len(self.lines)
            mark    = (self.counter, dict(self.kinds), self.level)
            try:
                handler = getattr(self, 'st_' + type(node).__name__, None)
                if handler is None:
                    raise Untranslatable(f'{type(node).__name__} statements are not supported')
                handler(node)
            except Untranslatable as err:
                del self.lines[start:]
                self.counter, self.kinds, self.level = mark
                self.warn(node.lineno, f'not translated ({err}) : {self.src(node).splitlines()[0].strip()}')
                self.emit(f'% NOT TRANSLATED ({err}), ScriptBody.py line {node.lineno + self.line_offset} :')
                for l in self.src(node).splitlines():
                    self.emit('%   ' + l)
                continue
            com = self.inline_comment(node.lineno)
            if com and len(self.lines) > start:
                self.lines[start] += '   ' + com

    def block(self, stmts):
        self.level += 1
        self.body(stmts)
        self.level -= 1

    def st_Pass(self, node):        pass
    def st_Break(self, node):       self.emit('break;')
    def st_Continue(self, node):    self.emit('continue;')
    def st_Global(self, node):      pass
    def st_Nonlocal(self, node):    pass

    def st_Import(self, node):
        for a in node.names:
            if a.name in MODULES:
                self.module_alias[a.asname or a.name] = MODULES[a.name]

    def st_ImportFrom(self, node):
        if node.module in MODULES:
            for a in node.names:
                if a.name == '*':
                    raise Untranslatable('from ... import * : import the names you use by name')
                self.from_imports[a.asname or a.name] = f'{MODULES[node.module]}.{a.name}'

    # --- assignments ---------------------------------------------------------------------------------------------------
    def st_Assign(self, node):
        first = node.targets[0]
        self.assign(first, node.value)
        for other in node.targets[1:]:                                  # a = b = value : b's value is copied to a
            self.assign(other, ast.copy_location(self.as_load(first), node))

    def st_AnnAssign(self, node):
        if node.value is not None:
            self.assign(node.target, node.value)

    def st_AugAssign(self, node):
        self.assign(node.target, ast.copy_location(ast.BinOp(left=self.as_load(node.target), op=node.op, right=node.value), node))

    @staticmethod
    def as_load(node):
        """ A copy of a target expression usable as a value. """
        new = ast.parse(ast.unparse(node), mode='eval').body
        return ast.copy_location(new, node)

    def assign(self, target, value):
        # a, b = x, y
        if isinstance(target, (ast.Tuple, ast.List)):
            if not isinstance(value, (ast.Tuple, ast.List)) or len(value.elts) != len(target.elts):
                raise Untranslatable('unpacking is only supported from a tuple / list of the same length')
            assigned = {n.id for t in target.elts for n in ast.walk(t) if isinstance(n, ast.Name)}
            used     = {n.id for v in value.elts for n in ast.walk(v) if isinstance(n, ast.Name)}
            if assigned & used:                                         # a, b = b, a : evaluate every value first
                temps = []
                for v in value.elts:
                    t = self.tmp('t')
                    e = self.expr(v)
                    self.emit(f'{t} = {e.code};')
                    temps.append((t, e.kind))
                for tg, (t, kind) in zip(target.elts, temps):
                    self.store(tg, OExpr(t, kind=kind))
            else:
                for tg, v in zip(target.elts, value.elts):
                    self.assign(tg, v)
            return

        # x = a if cond else b  ->  if block (Octave has no conditional expression)
        if isinstance(value, ast.IfExp):
            self.emit(f'if {self.cond(value.test)}')
            self.level += 1
            self.assign(target, value.body)
            self.level -= 1
            self.emit('else')
            self.level += 1
            self.assign(target, value.orelse)
            self.level -= 1
            self.emit('end')
            return

        self.store(target, self.expr(value))

    def store(self, target, value):
        """ Emit target = value (value already translated). """
        if isinstance(target, ast.Name):
            if target.id in ('mdlVars', 'mapVars'):
                raise Untranslatable(f'{target.id} itself cannot be reassigned')
            self.kinds[target.id] = value.kind
            self.emit(f'{self.oname(target.id)} = {value.code};')
            return
        if isinstance(target, ast.Starred):
            raise Untranslatable('starred assignment')
        lhs = self.expr(target, store=True)
        self.emit(f'{lhs.code} = {value.code};')
        if self.root_name(target) == 'mdlVars' and value.kind not in ('struct', 'cell', 'func'):
            # print the value given to the model parameter, as the Python run logs it
            self.emit(f"disp(sprintf('%-50s = %s', {octave_str(lhs.code)}, num2str({lhs.code}, 12)));")

    def st_Delete(self, node):
        for t in node.targets:
            if not isinstance(t, ast.Name):
                raise Untranslatable('del is only supported for variables')
            self.emit(f'clear {self.oname(t.id)};')

    # --- expression statements -------------------------------------------------------------------------------------------
    def st_Expr(self, node):
        v = node.value
        if isinstance(v, ast.Constant) and isinstance(v.value, str):                      # docstring -> comment
            for l in v.value.strip().splitlines():
                self.emit('% ' + l.strip())
            return
        if isinstance(v, ast.Call):
            f = v.func
            if isinstance(f, ast.Name) and f.id == 'print' and f.id not in self.locals:
                self.emit(f'disp({self.print_args(v)});')
                return
            if isinstance(f, ast.Attribute) and f.attr in ('append', 'extend') and len(v.args) == 1:
                base = self.expr(f.value)
                arg  = self.expr(v.args[0])
                if f.attr == 'append':
                    if base.kind == 'cell' or arg.kind == 'str':
                        self.emit(f'{base.code}{{end+1}} = {arg.code};')
                    else:
                        self.emit(f'{base.code}(end+1) = {arg.code};')
                else:
                    self.emit(f'{base.code} = [{base.code}, {arg.code}];')
                return
        self.emit(self.expr(v).code + ';')

    def print_args(self, call):
        """ The disp() argument for print(*args, sep=' '). """
        sep = ' '
        for kw in call.keywords:
            if kw.arg == 'sep':
                if not (isinstance(kw.value, ast.Constant) and isinstance(kw.value.value, str)):
                    raise Untranslatable('print sep must be a constant string')
                sep = kw.value.value
            elif kw.arg not in ('end', 'flush'):
                raise Untranslatable(f'print {kw.arg}= is not supported')
        parts = [self.expr(a) for a in call.args]
        if not parts:
            return "''"
        if len(parts) == 1:
            return parts[0].code if parts[0].kind == 'str' else f'num2str({parts[0].code})'
        pieces = []
        for n, p in enumerate(parts):
            if n and sep:
                pieces.append(octave_str(sep))
            pieces.append(p.code if p.kind == 'str' else f'num2str({p.code})')
        return '[' + ', '.join(pieces) + ']'

    # --- control flow ----------------------------------------------------------------------------------------------------
    def st_If(self, node):
        self.emit(f'if {self.cond(node.test)}')
        self.block(node.body)
        orelse = node.orelse
        while len(orelse) == 1 and isinstance(orelse[0], ast.If):                 # elif chain
            self.flush_comments(orelse[0].lineno)
            self.emit(f'elseif {self.cond(orelse[0].test)}')
            self.block(orelse[0].body)
            orelse = orelse[0].orelse
        if orelse:
            self.emit('else')
            self.block(orelse)
        self.emit('end')

    def st_While(self, node):
        if node.orelse:
            raise Untranslatable('while ... else')
        self.emit(f'while {self.cond(node.test)}')
        self.block(node.body)
        self.emit('end')

    def st_For(self, node):
        if node.orelse:
            raise Untranslatable('for ... else')
        it, target = node.iter, node.target

        def name_of(t):
            if not isinstance(t, ast.Name):
                raise Untranslatable('for loop variables must be plain names')
            return t.id

        call = it if isinstance(it, ast.Call) and not it.keywords else None
        fname = call.func.id if call and isinstance(call.func, ast.Name) and call.func.id not in self.locals else None

        # for k in range(...)
        if fname == 'range':
            var = name_of(target)
            self.kinds[var] = 'num'
            self.emit(f'for {self.oname(var)} = {self.range_expr(call.args)}')
            self.block(node.body)
            self.emit('end')
            return

        # for n, x in enumerate(seq[, start])
        if fname == 'enumerate' and isinstance(target, ast.Tuple) and len(target.elts) == 2:
            idx_var, val_var = name_of(target.elts[0]), name_of(target.elts[1])
            seq     = self.expr(call.args[0])
            start   = self.expr(call.args[1]).code if len(call.args) > 1 else '0'
            s, k    = self.tmp('seq'), self.tmp('k')
            self.emit(f'{s} = {seq.code};')
            self.emit(f'for {k} = 1:numel({s})')
            self.level += 1
            self.kinds[idx_var] = 'num'
            self.emit(f'{self.oname(idx_var)} = {k} - 1' + (f' + {start};' if start != '0' else ';'))
            self.loop_item(val_var, s, k, seq.kind)
            self.level -= 1
            self.block(node.body)
            self.emit('end')
            return

        # for a, b in zip(x, y)
        if fname == 'zip' and isinstance(target, ast.Tuple) and len(target.elts) == len(call.args):
            vars_   = [name_of(t) for t in target.elts]
            seqs    = [self.expr(a) for a in call.args]
            temps   = []
            for sq in seqs:
                t = self.tmp('seq')
                self.emit(f'{t} = {sq.code};')
                temps.append(t)
            k = self.tmp('k')
            self.emit(f'for {k} = 1:min([' + ', '.join(f'numel({t})' for t in temps) + '])')
            self.level += 1
            for v, t, sq in zip(vars_, temps, seqs):
                self.loop_item(v, t, k, sq.kind)
            self.level -= 1
            self.block(node.body)
            self.emit('end')
            return

        # for key, val in d.items() / for key in d.keys() (dict = Octave struct)
        if (isinstance(it, ast.Call) and isinstance(it.func, ast.Attribute) and it.func.attr in ('items', 'keys', 'values')
                and not it.args):
            d       = self.expr(it.func.value)
            s, fn, k = self.tmp('s'), self.tmp('fn'), self.tmp('k')
            self.emit(f'{s} = {d.code};')
            self.emit(f'{fn} = fieldnames({s});')
            self.emit(f'for {k} = 1:numel({fn})')
            self.level += 1
            if it.func.attr == 'items':
                if not (isinstance(target, ast.Tuple) and len(target.elts) == 2):
                    raise Untranslatable('for over .items() needs two loop variables')
                key_var, val_var = name_of(target.elts[0]), name_of(target.elts[1])
                self.kinds[key_var], self.kinds[val_var] = 'str', None
                self.emit(f'{self.oname(key_var)} = {fn}{{{k}}};')
                self.emit(f'{self.oname(val_var)} = {s}.({fn}{{{k}}});')
            elif it.func.attr == 'keys':
                var = name_of(target)
                self.kinds[var] = 'str'
                self.emit(f'{self.oname(var)} = {fn}{{{k}}};')
            else:
                var = name_of(target)
                self.kinds[var] = None
                self.emit(f'{self.oname(var)} = {s}.({fn}{{{k}}});')
            self.level -= 1
            self.block(node.body)
            self.emit('end')
            return

        # for x in [1, 2, 3]  (a row vector literal: Octave loops over its elements directly)
        var = name_of(target)
        seq = self.expr(it)
        if isinstance(it, (ast.List, ast.Tuple)) and seq.kind == 'num':
            self.kinds[var] = 'num'
            self.emit(f'for {self.oname(var)} = {seq.code}')
            self.block(node.body)
            self.emit('end')
            return

        # for x in seq  (any sequence: looped by index, so a column vector or a cell also gives one element at a time)
        s, k = self.tmp('seq'), self.tmp('k')
        self.emit(f'{s} = {seq.code};')
        self.emit(f'for {k} = 1:numel({s})')
        self.level += 1
        self.loop_item(var, s, k, seq.kind)
        self.level -= 1
        self.block(node.body)
        self.emit('end')

    def loop_item(self, var, seq, k, kind):
        """ var = k-th element of seq (cell -> {}, else ()). """
        if kind == 'cell':
            self.kinds[var] = 'str'
            self.emit(f'{self.oname(var)} = {seq}{{{k}}};')
        elif kind == 'str':
            self.kinds[var] = 'str'
            self.emit(f'{self.oname(var)} = {seq}({k});')
        else:
            self.kinds[var] = None
            self.emit(f'if iscell({seq}), {self.oname(var)} = {seq}{{{k}}}; else, {self.oname(var)} = {seq}({k}); end')

    def range_expr(self, args):
        """ Octave row vector equal to Python range(*args). """
        a = [self.expr(x) for x in args]
        if not 1 <= len(a) <= 3:
            raise Untranslatable('range() takes 1 to 3 arguments')
        if len(a) == 1:
            start, stop, step = OExpr('0', kind='num'), a[0], None
        else:
            start, stop, step = a[0], a[1], (a[2] if len(a) == 3 else None)
        # last value = stop - 1 for a positive step, stop + 1 for a negative one (ranges are of integers)
        if step is None or not step.code.lstrip('(').startswith('-'):
            last = self.minus_one(stop, -1)
        else:
            last = self.minus_one(stop, +1)
        if step is None:
            return f'{start.at(P_ADD)}:{last}'
        return f'{start.at(P_ADD)}:{step.at(P_ADD)}:{last}'

    @staticmethod
    def minus_one(e, delta):
        """ e + delta, folded when e is an integer literal. """
        if re.fullmatch(r'-?\d+', e.code):
            return str(int(e.code) + delta)
        return f'({e.at(P_ADD)} {"-" if delta < 0 else "+"} 1)'

    # --- errors ----------------------------------------------------------------------------------------------------------
    def st_Assert(self, node):
        msg = self.expr(node.msg).code if node.msg is not None else octave_str('Assertion failed: ' + self.src(node.test))
        self.emit(f'if ~{self.expr_bool(node.test).at(P_UNARY)}')
        self.level += 1
        self.emit(f'error({msg});')
        self.level -= 1
        self.emit('end')

    def st_Raise(self, node):
        exc = node.exc
        if exc is None:
            self.emit('rethrow(lasterror());')
            return
        if isinstance(exc, ast.Call) and exc.args:
            arg = self.expr(exc.args[0])
            self.emit(f'error({arg.code if arg.kind == "str" else "num2str(" + arg.code + ")"});')
        else:
            self.emit(f"error({octave_str(self.src(exc))});")

    def st_Try(self, node):
        if node.finalbody or node.orelse:
            raise Untranslatable('try ... else / finally')
        if len(node.handlers) != 1:
            raise Untranslatable('try needs exactly one except clause')
        h = node.handlers[0]
        self.emit('try')
        self.block(node.body)
        if h.name:
            self.kinds[h.name] = 'exc'
            self.emit(f'catch {self.oname(h.name)}')
        else:
            self.emit('catch')
        self.block(h.body)
        self.emit('end')

    # --- functions -------------------------------------------------------------------------------------------------------
    def st_FunctionDef(self, node):
        body = [s for s in node.body if not (isinstance(s, ast.Expr) and isinstance(s.value, ast.Constant))]
        a    = node.args
        if (len(body) != 1 or not isinstance(body[0], ast.Return) or body[0].value is None or node.decorator_list
                or a.vararg or a.kwarg or a.kwonlyargs or a.defaults or a.posonlyargs):
            raise Untranslatable('only one-line functions (def f(x): return <expression>) are supported')
        params = [p.arg for p in a.args]
        self.funcs.add(node.name)
        self.kinds[node.name] = 'func'
        self.emit(f'{self.oname(node.name)} = {self.anon(params, body[0].value)};')

    def expr_in_lambda(self, params, node):
        """ node translated with params as anonymous-function parameters. """
        self.lambda_params.append(set(params))
        try:
            return self.expr(node)
        finally:
            self.lambda_params.pop()

    def anon(self, params, body_node):
        """ @(params) expression """
        return f"@({', '.join(self.oname(p) for p in params)}) {self.expr_in_lambda(params, body_node).code}"

    #?-------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------
    #?  Expressions
    #?-------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------
    def expr(self, node, store=False):
        handler = getattr(self, 'ex_' + type(node).__name__, None)
        if handler is None:
            raise Untranslatable(f'{type(node).__name__} expressions are not supported')
        return handler(node, store) if handler.__code__.co_argcount == 3 else handler(node)

    def expr_bool(self, node):
        return self.expr(node)

    def cond(self, node):
        return self.expr(node).code

    def ex_Constant(self, node):
        return octave_literal(node.value)

    def in_lambda(self, name):
        return any(name in s for s in self.lambda_params)

    def ex_Name(self, node):
        n = node.id
        if self.in_lambda(n):
            return OExpr(self.oname(n), kind=None)
        if n in self.locals:
            return OExpr(self.oname(n), kind=self.kinds.get(n))
        if re.fullmatch(r'X([1-9]|10)', n):                     # X1 ... X10 = 0 ... 9
            return OExpr(str(int(n[1:]) - 1), kind='num')
        if n == 'iterNumber':
            return OExpr('(sim - 1)', kind='num')
        if n == 'ResultsPath':
            return OExpr('CSV_PREFIX', kind='str')
        if n == 'mdlVars':
            return OExpr('simStruct.ModelVars', kind='struct')
        if n in self.from_imports:
            q = self.from_imports[n].split('.', 1)[1]
            if q in CONSTANTS:
                return OExpr(CONSTANTS[q], kind='num')
        if n in self.module_constants:
            return octave_literal(self.module_constants[n])
        if n in ('mapVars', 'Map', 'OptStruct', 'Thread', 'misc', 'crash', 'paramProcess', 'dataProcess', 'dp',
                 'PM', 'PP', 'TD') or n in MODULES or n in self.module_alias:
            raise Untranslatable(f'{n} is only available in Python')
        if n in ('True', 'False', 'None'):
            return octave_literal({'True': True, 'False': False, 'None': None}[n])
        self.warn(node.lineno, f"name '{n}' is not defined in the section: used as is in Octave")
        return OExpr(n)

    def ex_Attribute(self, node, store=False):
        if self.root_name(node) == 'dp' and 'dp' not in self.locals:
            return self.dp_value(node)
        q = self.qualname(node)
        if q:
            attr = q.split('.', 1)[1]
            if attr in CONSTANTS:
                return OExpr(CONSTANTS[attr], kind='num')
            raise Untranslatable(f'{q} is not translated')
        base = self.expr(node.value)
        if base.kind == 'exc' and node.attr in ('args', 'message'):
            return OExpr(f'{base.code}.message', kind='str')
        if node.attr in ('T',):
            return OExpr(f"{base.at(P_POW)}.'", P_POW)
        if node.attr in ('size',):
            return OExpr(f'numel({base.code})', kind='num')
        return OExpr(f'{base.at(P_ATOM)}.{node.attr}')

    def dp_value(self, node):
        """ Value of a dp.<...> expression, read now from the Dependencies module. """
        if self.dp is None:
            raise Untranslatable('dp is not available to read the value from')
        try:
            value = eval(compile(ast.Expression(body=node), '<ScriptBody>', 'eval'), {'__builtins__': {}}, {'dp': self.dp})
        except Exception as err:
            raise Untranslatable(f'could not read {self.src(node)} : {err}')
        return octave_literal(value)

    # --- indexing --------------------------------------------------------------------------------------------------------
    def ex_Subscript(self, node, store=False):
        if self.root_name(node) == 'dp' and 'dp' not in self.locals and not store:
            return self.dp_value(node)

        # mapVars[X1] / mapVars[X1][n]
        chain, base = [], node
        while isinstance(base, ast.Subscript):
            chain.insert(0, base.slice)
            base = base.value
        if isinstance(base, ast.Name) and base.id == 'mapVars' and 'mapVars' not in self.locals:
            if store:
                raise Untranslatable('mapVars cannot be assigned to')
            return self.mapvars_ref(chain)

        b   = self.expr(node.value, store)
        sl  = node.slice
        if isinstance(sl, ast.Index):                           # Python < 3.9 wraps the slice
            sl = sl.value

        # field of a struct : d['key'] -> d.key ; d[name] -> d.(name) when name holds a string
        if isinstance(sl, ast.Constant) and isinstance(sl.value, str):
            f = sl.value
            return OExpr(f'{b.at(P_ATOM)}.{f}' if re.fullmatch(r'[A-Za-z]\w*', f) else f"{b.at(P_ATOM)}.({octave_str(f)})")
        idx_kind = self.kinds.get(sl.id) if isinstance(sl, ast.Name) and sl.id in self.locals else None
        if idx_kind == 'str' or (b.kind == 'struct' and not isinstance(sl, (ast.Slice, ast.Tuple, ast.Constant))):
            return OExpr(f'{b.at(P_ATOM)}.({self.expr(sl).code})')

        # element(s) of an array / cell : 0-based -> 1-based
        if isinstance(sl, ast.Tuple):
            parts = [self.index(e) for e in sl.elts]
        else:
            parts = [self.index(sl)]
        open_, close = ('{', '}') if b.kind == 'cell' and not isinstance(sl, ast.Slice) else ('(', ')')
        kind = 'str' if b.kind == 'cell' else (b.kind if b.kind in ('num', 'str', 'bool') else None)
        return OExpr(f"{b.at(P_ATOM)}{open_}{', '.join(parts)}{close}", kind=kind)

    def index(self, sl):
        """ Octave index for a Python index or slice. """
        if isinstance(sl, ast.Slice):
            if sl.step is not None:
                s = self.expr(sl.step)
                if s.code == '-1' or (isinstance(sl.step, ast.UnaryOp) and self.src(sl.step).replace(' ', '') == '-1'):
                    if sl.lower is None and sl.upper is None:
                        return 'end:-1:1'
                raise Untranslatable('slices with a step are only supported as [::-1]')
            lo = '1' if sl.lower is None else self.index(sl.lower)
            if sl.upper is None:
                hi = 'end'
            else:
                hi = self.end_index(sl.upper)
            return f'{lo}:{hi}'
        if isinstance(sl, ast.Constant) and isinstance(sl.value, int):
            return str(sl.value + 1) if sl.value >= 0 else ('end' if sl.value == -1 else f'end{sl.value + 1}')
        if isinstance(sl, ast.UnaryOp) and isinstance(sl.op, ast.USub) and isinstance(sl.operand, ast.Constant):
            v = -sl.operand.value
            return 'end' if v == -1 else f'end{v + 1}'
        e = self.expr(sl)
        if re.fullmatch(r'\d+', e.code):
            return str(int(e.code) + 1)
        return f'{e.at(P_ADD)} + 1'

    def end_index(self, node):
        """ Octave index of the last element of a Python slice that stops before node. """
        if isinstance(node, ast.Constant) and isinstance(node.value, int):
            return str(node.value) if node.value >= 0 else f'end{node.value}'
        if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.USub) and isinstance(node.operand, ast.Constant):
            return f'end-{node.operand.value}'
        return self.expr(node).code

    def mapvars_ref(self, chain):
        """ Octave reference to mapVars[...][...]. """
        def column(sl):
            if isinstance(sl, ast.Name) and re.fullmatch(r'X([1-9]|10)', sl.id) and sl.id not in self.locals:
                return str(int(sl.id[1:]))
            return self.index(sl)

        if not chain:
            raise Untranslatable('mapVars must be indexed')
        col = column(chain[0])
        if self.mapvars_dim == 3:
            ref = f'data{{sim}}{{{col}}}'
            if len(chain) == 1 : return OExpr(ref, kind='num')
            if len(chain) == 2 : return OExpr(f'{ref}({self.index(chain[1])})', kind='num')
        else:
            if len(chain) == 1 : return OExpr(f'data(sim, {col})', kind='num')
        raise Untranslatable('too many indices on mapVars for this sweep mode')

    # --- operators -------------------------------------------------------------------------------------------------------
    BINOPS = {
        ast.Add: ('+', P_ADD), ast.Sub: ('-', P_ADD), ast.Mult: ('.*', P_MUL), ast.Div: ('./', P_MUL),
        ast.Pow: ('.^', P_POW), ast.MatMult: ('*', P_MUL), ast.BitAnd: ('&', P_AND), ast.BitOr: ('|', P_OR),
    }

    def ex_BinOp(self, node):
        l, r, op = self.expr(node.left), self.expr(node.right), type(node.op)

        # strings : 'a' + b -> ['a', b] ; 'fmt %g' % x -> sprintf('fmt %g', x)
        if op is ast.Add and (l.kind == 'str' or r.kind == 'str'):
            return OExpr(f'[{l.code}, {r.code}]', kind='str')
        if op is ast.Add and (l.kind == 'cell' or r.kind == 'cell'):
            return OExpr(f'[{l.code}, {r.code}]', kind='cell')
        if op is ast.Mod and l.kind == 'str':
            args = [self.expr(e).code for e in node.right.elts] if isinstance(node.right, ast.Tuple) else [r.code]
            return OExpr(f"sprintf({l.code}, {', '.join(args)})", kind='str')
        if op is ast.Mult and l.kind == 'str':
            return OExpr(f'repmat({l.code}, 1, {r.code})', kind='str')

        if op is ast.FloorDiv:  return OExpr(f'floor({l.at(P_MUL)} ./ {r.at(P_MUL + 1)})', kind='num')
        if op is ast.Mod:       return OExpr(f'mod({l.code}, {r.code})', kind='num')
        if op is ast.BitXor:    return OExpr(f'bitxor({l.code}, {r.code})', kind='num')
        if op is ast.LShift:    return OExpr(f'bitshift({l.code}, {r.code})', kind='num')
        if op is ast.RShift:    return OExpr(f'bitshift({l.code}, -{r.at(P_UNARY)})', kind='num')
        if op not in self.BINOPS:
            raise Untranslatable(f'operator {op.__name__}')
        sym, p = self.BINOPS[op]
        if op is ast.Pow:
            # Python ** is right-associative and binds tighter than unary minus on its left; Octave .^ is left-associative
            return OExpr(f'{l.at(P_ATOM)}{sym}{r.at(P_ATOM)}', P_POW, 'num')
        kind = 'num' if l.kind in ('num', 'bool') and r.kind in ('num', 'bool') else None
        return OExpr(f'{l.at(p)} {sym} {r.at(p + 1)}', p, kind)

    def ex_UnaryOp(self, node):
        v, op = self.expr(node.operand), type(node.op)
        if op is ast.USub:
            if re.fullmatch(r'[\d.]+(e[-+]?\d+)?', v.code):
                return OExpr('-' + v.code, P_UNARY, 'num')
            return OExpr(f'-{v.at(P_UNARY)}', P_UNARY, v.kind)
        if op is ast.UAdd:      return OExpr(f'+{v.at(P_UNARY)}', P_UNARY, v.kind)
        if op is ast.Not:       return OExpr(f'~{v.at(P_UNARY)}', P_UNARY, 'bool')
        raise Untranslatable('operator ~ (bit inversion)')

    def ex_BoolOp(self, node):
        sym, p = ('&&', P_ANDAND) if isinstance(node.op, ast.And) else ('||', P_OROR)
        parts = [self.expr(v).at(p + 1) for v in node.values]
        return OExpr(f' {sym} '.join(parts), p, 'bool')

    CMPOPS = {ast.Eq: '==', ast.NotEq: '~=', ast.Lt: '<', ast.LtE: '<=', ast.Gt: '>', ast.GtE: '>='}

    def ex_Compare(self, node):
        tests   = []
        left    = node.left
        for op, right in zip(node.ops, node.comparators):
            tests.append(self.compare(left, type(op), right))
            left = right
        if len(tests) == 1:
            return tests[0]
        return OExpr(' && '.join(t.at(P_ANDAND + 1) for t in tests), P_ANDAND, 'bool')

    def compare(self, lnode, op, rnode):
        # x is None / x is not None
        if op in (ast.Is, ast.IsNot):
            if isinstance(rnode, ast.Constant) and rnode.value is None:
                l = self.expr(lnode)
                return OExpr(f'isempty({l.code})' if op is ast.Is else f'~isempty({l.code})', P_ATOM if op is ast.Is else P_UNARY, 'bool')
            op = ast.Eq if op is ast.Is else ast.NotEq
        l, r = self.expr(lnode), self.expr(rnode)
        if op in (ast.In, ast.NotIn):
            if r.kind == 'str' and l.kind == 'str':
                code = f'~isempty(strfind({r.code}, {l.code}))'
            elif r.kind == 'struct':
                code = f'isfield({r.code}, {l.code})'
            else:
                code = f'ismember({l.code}, {r.code})'
            if op is ast.NotIn:
                return OExpr(f'~{code}' if not code.startswith('~') else code[1:], P_UNARY, 'bool')
            return OExpr(code, P_UNARY if code.startswith('~') else P_ATOM, 'bool')
        if (l.kind == 'str' or r.kind == 'str') and op in (ast.Eq, ast.NotEq):
            code = f'strcmp({l.code}, {r.code})'
            return OExpr(code if op is ast.Eq else f'~{code}', P_ATOM if op is ast.Eq else P_UNARY, 'bool')
        return OExpr(f'{l.at(P_CMP + 1)} {self.CMPOPS[op]} {r.at(P_CMP + 1)}', P_CMP, 'bool')

    def ex_IfExp(self, node):
        # merge() evaluates both branches, like any Octave function call: fine for values, use an if statement for side effects
        return OExpr(f'merge({self.expr(node.test).code}, {self.expr(node.body).code}, {self.expr(node.orelse).code})',
                     kind=None)

    # --- containers ------------------------------------------------------------------------------------------------------
    def ex_List(self, node):
        if any(isinstance(e, ast.Starred) for e in node.elts):
            raise Untranslatable('starred elements in a list')
        elts = [self.expr(e) for e in node.elts]
        if not elts:
            return OExpr('[]', kind='num')
        # [[1, 2], [3, 4]] -> matrix
        if all(isinstance(e, (ast.List, ast.Tuple)) for e in node.elts) and all(x.kind == 'num' for x in elts):
            rows = [x.code[1:-1] for x in elts]
            return OExpr('[' + '; '.join(rows) + ']', kind='num')
        if any(x.kind in ('str', 'cell', 'struct', 'func') for x in elts):
            return OExpr('{' + ', '.join(x.code for x in elts) + '}', kind='cell')
        return OExpr('[' + ', '.join(x.code for x in elts) + ']', kind='num')

    ex_Tuple = ex_List

    def ex_Dict(self, node):
        items = []
        for k, v in zip(node.keys, node.values):
            if k is None or not (isinstance(k, ast.Constant) and isinstance(k.value, str)):
                raise Untranslatable('dict keys must be constant strings (they become struct fields)')
            ve = self.expr(v)
            items.append(f"'{k.value}', {{{ve.code}}}" if ve.kind == 'cell' else f"'{k.value}', {ve.code}")
        return OExpr(f"struct({', '.join(items)})" if items else 'struct()', kind='struct')

    def ex_ListComp(self, node):
        if len(node.generators) != 1 or node.generators[0].is_async:
            raise Untranslatable('list comprehensions with more than one for')
        g = node.generators[0]
        if not isinstance(g.target, ast.Name):
            raise Untranslatable('list comprehension variables must be plain names')
        var = g.target.id
        if isinstance(g.iter, ast.Call) and isinstance(g.iter.func, ast.Name) and g.iter.func.id == 'range':
            seq = OExpr(f'({self.range_expr(g.iter.args)})', kind='num')
        else:
            seq = self.expr(g.iter)
        if g.ifs:
            mask = ' && '.join(self.expr_in_lambda([var], c).at(P_ANDAND + 1) for c in g.ifs)
            seq  = OExpr(f'{seq.at(P_ATOM)}(arrayfun(@({self.oname(var)}) {mask}, {seq.code}))', kind=seq.kind)
        body = self.anon([var], node.elt)
        return OExpr(f'arrayfun({body}, {seq.code})', kind='num')

    ex_GeneratorExp = ex_ListComp

    def ex_Lambda(self, node):
        a = node.args
        if a.vararg or a.kwarg or a.kwonlyargs or a.defaults:
            raise Untranslatable('lambda with *args, **kwargs or defaults')
        return OExpr(self.anon([p.arg for p in a.args], node.body), kind='func')

    def ex_JoinedStr(self, node):
        """ f-string -> sprintf """
        fmt, args = '', []
        for part in node.values:
            if isinstance(part, ast.Constant):
                fmt += part.value.replace('\\', '\\\\').replace('%', '%%').replace('\n', '\\n').replace('\t', '\\t')
            elif isinstance(part, ast.FormattedValue):
                v    = self.expr(part.value)
                spec = ''
                if part.format_spec is not None:
                    if not all(isinstance(p, ast.Constant) for p in part.format_spec.values):
                        raise Untranslatable('nested f-string format')
                    spec = ''.join(p.value for p in part.format_spec.values)
                if spec:
                    m = re.fullmatch(r'([<>^]?)([+ ]?)(0?)(\d*)(\.\d+)?([dfeEgGxXos%]?)', spec)
                    if not m:
                        raise Untranslatable(f'f-string format {spec!r}')
                    align, sign, zero, width, prec, typ = m.groups()
                    if typ == '%':
                        fmt += f"%{sign}{width}{prec or '.6'}f%%"
                        args.append(f'100 .* {v.at(P_MUL)}')
                        continue
                    fmt += '%' + ('-' if align == '<' else '') + sign + zero + width + (prec or '') + (typ or 'g')
                    args.append(v.code)
                else:
                    fmt += '%s'
                    args.append(v.code if v.kind == 'str' else f'num2str({v.code})')
        return OExpr(f"sprintf({octave_str(fmt)}{''.join(', ' + a for a in args)})", kind='str')

    # --- calls -----------------------------------------------------------------------------------------------------------
    def ex_Call(self, node):
        f = node.func

        # method calls on strings / arrays
        if isinstance(f, ast.Attribute) and not self.qualname(f) and self.root_name(f) != 'dp':
            return self.method_call(node)

        if any(isinstance(a, ast.Starred) for a in node.args):
            raise Untranslatable('*args in a call')

        # name of the function : 'sqrt' for sqrt / np.sqrt / math.sqrt / from math import sqrt
        q = self.qualname(f)
        if q:
            mod, name = q.split('.', 1)
        elif isinstance(f, ast.Name):
            mod, name = None, f.id
            if self.in_lambda(name) or name in self.locals:                  # local function / function handle
                args = [self.expr(a).code for a in node.args]
                return OExpr(f"{self.oname(name)}({', '.join(args)})")
        else:
            if self.root_name(f) == 'dp':
                raise Untranslatable('calls to dp functions are only available in Python')
            raise Untranslatable(f'call of {self.src(f)}')

        if name == 'range' and mod is None:
            return OExpr(f'({self.range_expr(node.args)})', kind='num')
        kw   = {k.arg: k.value for k in node.keywords}
        args = [self.expr(a) for a in node.args]
        A    = [a.code for a in args]
        special = getattr(self, 'fn_' + name, None)
        if special is not None:
            return special(args, kw, mod)
        if kw:
            raise Untranslatable(f'keyword arguments of {name}()')
        if name in SAME_ARGS:
            target = SAME_ARGS[name]
            if target is None:
                if len(A) != 1: raise Untranslatable(f'{name}() with {len(A)} arguments')
                return args[0]
            kind = 'bool' if target in ('logical', 'isnan', 'isinf', 'isfinite', 'any', 'all') else 'num'
            return OExpr(f"{target}({', '.join(A)})", kind=kind)
        if mod is not None:
            raise Untranslatable(f'{mod}.{name}() is not translated')
        if name in ('print', 'input', 'open', 'eval', 'exec', 'getattr', 'setattr', 'type', 'isinstance', 'dict', 'set'):
            raise Untranslatable(f'{name}() is only available in Python')
        self.warn(node.lineno, f"function '{name}' is not known: called as is in Octave")
        return OExpr(f"{name}({', '.join(A)})")

    def method_call(self, node):
        f, m = node.func, node.func.attr
        base = self.expr(f.value)
        args = [self.expr(a) for a in node.args]
        A    = [a.code for a in args]
        if m in ('upper', 'lower') and not A:
            return OExpr(f'{m}({base.code})', kind='str')
        if m == 'strip' and not A:              return OExpr(f'strtrim({base.code})', kind='str')
        if m == 'replace' and len(A) == 2:      return OExpr(f'strrep({base.code}, {A[0]}, {A[1]})', kind='str')
        if m == 'startswith' and len(A) == 1:   return OExpr(f'strncmp({base.code}, {A[0]}, numel({A[0]}))', kind='bool')
        if m == 'endswith' and len(A) == 1:
            return OExpr(f'(numel({base.code}) >= numel({A[0]}) && strcmp({base.code}(end-numel({A[0]})+1:end), {A[0]}))', kind='bool')
        if m == 'split' and len(A) <= 1:        return OExpr(f"strsplit({base.code}{', ' + A[0] if A else ''})", kind='cell')
        if m == 'join' and len(A) == 1:         return OExpr(f'strjoin({A[0]}, {base.code})', kind='str')
        if m == 'format':
            if node.keywords or base.kind != 'str' or not isinstance(f.value, ast.Constant):
                raise Untranslatable('str.format() is only supported with positional {} fields')
            fmt = f.value.value
            if re.search(r'\{[^}]', fmt):
                raise Untranslatable('str.format() is only supported with empty {} fields (use an f-string)')
            fmt = fmt.replace('%', '%%').replace('{}', '%s')
            conv = [a.code if a.kind == 'str' else f'num2str({a.code})' for a in args]
            return OExpr(f"sprintf({octave_str(fmt)}{''.join(', ' + c for c in conv)})", kind='str')
        if m == 'get' and 1 <= len(A) <= 2:
            default = A[1] if len(A) == 2 else '[]'
            return OExpr(f'merge(isfield({base.code}, {A[0]}), getfield({base.code}, {A[0]}), {default})')
        if m == 'copy' and not A:               return base
        if m in ('mean', 'sum', 'max', 'min', 'prod', 'cumsum', 'any', 'all') and not A:
            return OExpr(f'{m}({base.code})', kind='num')
        if m == 'tolist' and not A:             return base
        raise Untranslatable(f'method .{m}() is not translated')

    # --- functions with different arguments in Octave ------------------------------------------------------------------
    def fn_min(self, args, kw, mod, name='min'):
        if kw:
            raise Untranslatable(f'{name}() with keyword arguments')
        A = [a.code for a in args]
        if len(A) <= 2:
            return OExpr(f"{name}({', '.join(A)})", kind='num')
        return OExpr(f"{name}([{', '.join(A)}])", kind='num')

    def fn_max(self, args, kw, mod):
        return self.fn_min(args, kw, mod, 'max')

    def fn_round(self, args, kw, mod):
        n = args[1] if len(args) > 1 else (self.expr(kw['decimals']) if 'decimals' in kw else (self.expr(kw['ndigits']) if 'ndigits' in kw else None))
        if n is None or n.code == '0':
            return OExpr(f'round({args[0].code})', kind='num')
        return OExpr(f'round({args[0].at(P_MUL)} .* 10^{n.at(P_ATOM)}) ./ 10^{n.at(P_ATOM)}', P_MUL, 'num')

    fn_around = fn_round

    def fn_int(self, args, kw, mod):
        a = args[0]
        return OExpr(f'fix(str2double({a.code}))' if a.kind == 'str' else f'fix({a.code})', kind='num')

    def fn_float(self, args, kw, mod):
        if not args:
            return OExpr('0', kind='num')
        a = args[0]
        return OExpr(f'str2double({a.code})' if a.kind == 'str' else f'double({a.code})', kind='num')

    def fn_str(self, args, kw, mod):
        a = args[0]
        if a.kind == 'str':     return a
        if a.kind == 'exc':     return OExpr(f'{a.code}.message', kind='str')
        return OExpr(f'num2str({a.code})', kind='str')

    def fn_pow(self, args, kw, mod):
        if len(args) != 2:
            raise Untranslatable('pow() with a modulo')
        return OExpr(f'{args[0].at(P_ATOM)}.^{args[1].at(P_ATOM)}', P_POW, 'num')

    def fn_divmod(self, args, kw, mod):
        raise Untranslatable('divmod() (use // and %)')

    def fn_isinstance(self, args, kw, mod):
        raise Untranslatable('isinstance() is only available in Python')

    def fn_square(self, args, kw, mod):  return OExpr(f'{args[0].at(P_ATOM)}.^2', P_POW, 'num')
    def fn_cbrt(self, args, kw, mod):    return OExpr(f'nthroot({args[0].code}, 3)', kind='num')
    def fn_power(self, args, kw, mod):   return self.fn_pow(args, kw, mod)

    def fn_isclose(self, args, kw, mod):
        a, b = args[0].code, args[1].code
        rel  = self.expr(kw['rel_tol']).code if 'rel_tol' in kw else (self.expr(kw['rtol']).code if 'rtol' in kw else ('1e-09' if mod == 'math' else '1e-05'))
        abs_ = self.expr(kw['abs_tol']).code if 'abs_tol' in kw else (self.expr(kw['atol']).code if 'atol' in kw else ('0' if mod == 'math' else '1e-08'))
        if mod == 'math':
            return OExpr(f'abs({a} - {b}) <= max({rel} .* max(abs({a}), abs({b})), {abs_})', P_CMP, 'bool')
        return OExpr(f'abs({a} - {b}) <= ({abs_} + {rel} .* abs({b}))', P_CMP, 'bool')

    def fn_clip(self, args, kw, mod):
        return OExpr(f'min(max({args[0].code}, {args[1].code}), {args[2].code})', kind='num')

    def fn_linspace(self, args, kw, mod):
        n = args[2].code if len(args) > 2 else (self.expr(kw['num']).code if 'num' in kw else '50')
        if kw.get('endpoint') is not None:
            raise Untranslatable('linspace endpoint=')
        return OExpr(f'linspace({args[0].code}, {args[1].code}, {n})', kind='num')

    def fn_arange(self, args, kw, mod):
        if len(args) == 1:
            return OExpr(f'(0:({args[0].at(P_ADD)} - 1))', kind='num')
        step = args[2] if len(args) > 2 else OExpr('1', kind='num')
        # stop excluded : stop the colon range half a step before it (also right for non-integer steps)
        return OExpr(f'({args[0].at(P_ADD)}:{step.at(P_ADD)}:({args[1].at(P_ADD)} - {step.at(P_MUL)}/2))', kind='num')

    def fn_zeros(self, args, kw, mod, fill='zeros'):
        a = args[0]
        if a.code.startswith('[') and a.code.endswith(']'):                     # zeros((r, c)) -> zeros(r, c)
            return OExpr(f'{fill}({a.code[1:-1]})', kind='num')
        return OExpr(f'{fill}(1, {a.code})', kind='num')

    def fn_ones(self, args, kw, mod):
        return self.fn_zeros(args, kw, mod, 'ones')

    def fn_full(self, args, kw, mod):
        z = self.fn_zeros(args[:1], kw, mod, 'ones')
        return OExpr(f'{z.code} .* {args[1].at(P_MUL + 1)}', P_MUL, 'num')

    def fn_interp(self, args, kw, mod):
        # numpy holds the end values outside the table
        x, xp, fp = (a.code for a in args[:3])
        return OExpr(f'interp1({xp}, {fp}, min(max({x}, min({xp})), max({xp})))', kind='num')

    def fn_std(self, args, kw, mod, name='std'):
        ddof = self.expr(kw['ddof']).code if 'ddof' in kw else '0'
        opt  = '1' if ddof == '0' else '0'                                       # numpy ddof=0 = population (Octave opt 1)
        return OExpr(f'{name}({args[0].code}, {opt})', kind='num')

    def fn_var(self, args, kw, mod):
        return self.fn_std(args, kw, mod, 'var')


#?-------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------
#?  ScriptBody.py helpers
#?-------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------
START_MARKER = "#! -------------------------------------------------------------------------------------Don't change above this line"
END_MARKER   = "#! -------------------------------------------------------------------------------------Don't change under this line"


def extract_user_section(content):
    """
    The user section of ScriptBody.py (the lines between the two markers, with their indentation) and the number of its
    first line in the file. Returns (None, 0) if the markers are missing.
    """
    start = content.find(START_MARKER)
    end   = content.find(END_MARKER, start + 1) if start >= 0 else -1
    if start < 0 or end < 0:
        return None, 0
    section_start   = content.find('\n', start) + 1
    section_end     = content.rfind('\n', 0, end) + 1
    first_line      = content.count('\n', 0, section_start) + 1
    return content[section_start:section_end], first_line


def module_constants(content):
    """ NAME = <literal> assignments at the top level of ScriptBody.py, as {NAME: value}. """
    out = {}
    try:
        tree = ast.parse(content)
    except SyntaxError:
        return out
    for node in tree.body:
        if isinstance(node, ast.Assign) and len(node.targets) == 1 and isinstance(node.targets[0], ast.Name):
            try:
                out[node.targets[0].id] = ast.literal_eval(node.value)
            except (ValueError, SyntaxError, TypeError):
                pass
    return out


def translate_scriptbody(file_path, mapvars_dim=2, dp_module=None):
    """
    Octave lines for the user section of the ScriptBody.py file at file_path.

    Returns:
        (list[str]) : the Octave lines, in order (empty if the section is missing or empty)
    """
    with open(file_path, 'r', encoding='utf-8') as f:
        content = f.read()
    section, first_line = extract_user_section(content)
    if section is None:
        print('Warning: No assignements were made in scriptbody !')
        return []
    translator = PyToOctave(mapvars_dim, dp_module, module_constants(content), first_line)
    return translator.translate(section)
