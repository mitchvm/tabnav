from TabNav.src.enum import capture_levels
from TabNav.src.table import TableCell, TableRow
from bisect import bisect_left
import re
import unicodedata


# Unlike pipe tables, these formats get their column positions from other lines.
_RULE = r'(?m)^ {0,3}(?:-+(?: +-+)*|\+(?::?[-=]+:?\+)+) *$'
_COLUMNS = re.compile(r' *-+(?: +-+)+ *$')
_SOLID = re.compile(r' *-+ *$')


def _offsets(text, columns):
	"""Convert display columns into string offsets, including wide characters."""
	if not re.search(r'[^ -~]', text):
		return [c for c in columns if c <= len(text)]
	result = []
	width = 0
	for i, char in enumerate(text):
		if unicodedata.combining(char):
			continue
		if len(result) < len(columns) and width >= columns[len(result)]:
			result.append(i)
		if char == '\t':
			width += 4 - width % 4
		else:
			width += 2 if unicodedata.east_asian_width(char) in ('W', 'F') else 1
	if len(result) < len(columns) and width == columns[len(result)]:
		result.append(len(text))
	return result


class PandocTableParser:
	def __init__(self, view, capture_level):
		self.view = view
		self.level = capture_levels[capture_level][0]
		self.rules = None
		self.tables = {}

	def _line(self, row):
		if row < 0:
			return ''
		point = self.view.text_point(row, 0)
		if self.view.rowcol(point)[0] != row:
			return ''
		return self.view.substr(self.view.line(point))

	def _fixed_table(self, index):
		rule = self.rules[index]
		divider = self._line(rule)
		if not _COLUMNS.match(divider) or not self._line(rule + 1).strip():
			return None
		starts = [m.start() for m in re.finditer('-+', divider)]
		last = self.rules[index + 1] if index + 1 < len(self.rules) else None
		closing = self._line(last) if last is not None else ''
		if not self._line(rule - 1).strip():
			# Headerless tables must have a closing rule.
			if _SOLID.match(closing) or closing.rstrip() == divider.rstrip():
				return rule, last, starts
			return None
		if index and _SOLID.match(closing):
			top = self.rules[index - 1]
			if _SOLID.match(self._line(top)) and all(self._line(r).strip() for r in range(top + 1, rule)):
				# A multiline table can contain blank lines between its rows.
				return top, last, starts
		# Simple tables have a one-line header and end at a rule or blank line.
		end = rule + 1
		while end != last and self._line(end).strip():
			end += 1
		if end == last and not closing.lstrip().startswith('+'):
			return rule - 1, end, starts
		return rule - 1, end - 1, starts

	def _fixed_columns(self, row, index):
		# Only the closest rules can delimit a table containing this row.
		for i in (index - 1, index, index + 1):
			if i < 0 or i >= len(self.rules):
				continue
			if i not in self.tables:
				self.tables[i] = self._fixed_table(i)
			table = self.tables[i]
			if table and table[0] <= row <= table[1]:
				return table[2]

	def _grid_columns(self, row, index, text):
		# Only pipes at grid intersections are delimiters. A pipe inside
		# a cell is part of its text, even when it is unescaped.
		if not text.lstrip().startswith(('|', '+')):
			return None
		if index < len(self.rules) and self.rules[index] == row:
			return [i for i, c in enumerate(text) if c == '+']
		if not index or index == len(self.rules):
			return None
		above = self._line(self.rules[index - 1])
		below = self._line(self.rules[index])
		if not (above.lstrip().startswith('+') and below.lstrip().startswith('+')):
			return None
		columns = sorted(set(i for border in (above, below) for i, c in enumerate(border) if c == '+'))
		return [i for i in _offsets(text, columns) if text[i:i + 1] in ('|', '+')]

	def parse_row(self, line_content, row, line_start_point, cell_direction=1):
		if self.rules is None:
			# One native search per command, shared by all selected rows.
			self.rules = [self.view.rowcol(m.begin())[0] for m in self.view.find_all(_RULE)]
		index = bisect_left(self.rules, row)
		grid = self._grid_columns(row, index, line_content)
		spans = []
		if grid and len(grid) > 1:
			for left, right in zip(grid, grid[1:]):
				border = line_content[left] == '+' and line_content[right] == '+'
				spans.append((left + 1, right, border))
		else:
			starts = self._fixed_columns(row, index)
			if not starts:
				return None
			if not line_content.strip() or _SOLID.match(line_content):
				spans.append((0, len(line_content), True))
			else:
				border = bool(_COLUMNS.match(line_content))
				offsets = _offsets(line_content, starts)
				for col, start in enumerate(offsets):
					end = len(line_content)
					if col + 1 < len(offsets):
						end = offsets[col + 1]
						if line_content[end - 1].isspace():
							end -= 1
					spans.append((start, end, border))

		cells = []
		for col, (start, end, border) in enumerate(spans):
			level = max(self.level, capture_levels['markup'][0]) if border else self.level
			left, right = start, end
			if level == capture_levels['trimmed'][0]:
				content = line_content[start:end]
				left += len(content) - len(content.lstrip())
				right = max(left, start + len(content.rstrip()))
			elif level == capture_levels['cell'][0] and (grid or (col and line_content[start - 1].isspace())):
				left -= 1
			p = line_start_point
			cells.append(TableCell(row, col, p + left, p + right, p + start, p + end, level, cell_direction))
		return TableRow(row, cells) if cells else None
