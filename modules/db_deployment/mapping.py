"""
Mapping of the columns of the old table to the columns of the new table

* Column with the same name: its value is assigned. Db2 converts it (length, numeric precision, CCSID, ...).
* New column: left out of the insert, so it gets its default value.
* Removed column: dropped.
* Expression in the configuration ("columns"): an SQL expression over the columns of the old table,
  e.g. {"ORDDAT": "DATE(TIMESTAMP_FORMAT(DIGITS(ORDDT8), 'YYYYMMDD'))", "NEWCOL": "'X'"}.
  "*DEFAULT" leaves a column out, so it gets its default value.

Identity columns keep their values (OVERRIDING SYSTEM VALUE). Other generated columns
(e.g. row change timestamps) get new values, unless they have an expression.
"""
from __future__ import annotations

from modules.db_deployment.connection import Db_Deployment_Exception, sql_name


C_DEFAULT = '*DEFAULT'

# HAS_DEFAULT of QSYS2.SYSCOLUMNS: values for "no default" and ordinary defaults. All others are generated columns.
C_NOT_GENERATED = ('N', 'Y', 'D', 'F', 'J')

# Columns which can't be compared with "="
C_NOT_COMPARABLE_TYPES = ('BLOB', 'CLOB', 'DBCLOB', 'XML', 'DATALINK')



def is_identity(column: dict) -> bool:
    return (column.get('is_identity') or '').strip().upper() == 'YES'



def is_generated(column: dict) -> bool:
    return is_identity(column) or (column.get('has_default') or 'N').strip().upper() not in C_NOT_GENERATED



def is_generated_always(column: dict) -> bool:
    """Values of these columns can only be inserted with OVERRIDING SYSTEM VALUE and never be updated"""
    if is_identity(column):
        return (column.get('identity_generation') or '').strip().upper() == 'ALWAYS'
    return is_generated(column)



def get_increment(column: dict) -> int:
    """Increment of an identity column, negative if its values descend"""
    return int(column.get('identity_increment') or 1)



def is_in_identity_range(column: dict, value: int) -> bool:
    """MINVALUE/MAXVALUE of an identity column allow the value"""
    minimum, maximum = column.get('identity_minimum'), column.get('identity_maximum')
    return (minimum is None or value >= minimum) and (maximum is None or value <= maximum)



class Column_Mapping:
    """
    Attributes
    ----------
    columns : list[str]
        Columns of the new table which get a value from the old table, in the order of the new table
    expressions : list[str]
        SQL expression over the old table for each of the columns
    update_columns : list[str]
        Columns which can be set by an UPDATE (not generated always)
    compare_columns : list[str]
        Columns which can be compared to verify an insert
    identity_columns : list[str]
        Identity columns which get their value from the old table. They are restarted at the cut-over.
    overriding : bool
        Insert needs OVERRIDING SYSTEM VALUE
    warnings : list[str]
    """


    def __init__(self, old_columns: list[dict], new_columns: list[dict], expressions: dict|None=None):

        self.columns: list[str] = []
        self.expressions: list[str] = []
        self.update_columns: list[str] = []
        self.compare_columns: list[str] = []
        self.identity_columns: list[str] = []
        self.overriding = False
        self.warnings: list[str] = []

        self.old_columns = {c['column_name']: c for c in old_columns}
        self.new_columns = {c['column_name']: c for c in new_columns}

        old_names = set(self.old_columns)
        configured = {k.upper(): v for k, v in (expressions or {}).items()}
        self.configured = set(configured)
        new_names = {c['column_name'].upper() for c in new_columns}

        unknown = [k for k in configured if k not in new_names]
        if len(unknown) > 0:
            raise Db_Deployment_Exception(f"Expressions for columns which don't exist in the new table: {', '.join(unknown)}")

        missing = []

        for column in new_columns:

            name = column['column_name']
            expression = configured.get(name.upper())

            if expression is not None and str(expression).strip().upper() == C_DEFAULT:
                continue

            if expression is None:

                if is_generated(column) and not is_identity(column):
                    self.warnings.append(f"Column {name} is generated, it gets new values")
                    continue

                if name not in old_names:
                    if (column.get('is_nullable') or 'Y').strip().upper() == 'N' and (column.get('has_default') or 'N').strip().upper() == 'N':
                        missing.append(name)
                    continue

                expression = sql_name(name)

            self.columns.append(name)
            self.expressions.append(str(expression))

            if is_generated_always(column):
                self.overriding = True
            else:
                self.update_columns.append(name)

            if is_identity(column):
                self.identity_columns.append(name)

            if (column.get('data_type') or '').strip().upper() not in C_NOT_COMPARABLE_TYPES:
                self.compare_columns.append(name)

        if len(missing) > 0:
            raise Db_Deployment_Exception(f"New columns without default need an expression in the configuration: {', '.join(missing)}")

        if len(self.columns) == 0:
            raise Db_Deployment_Exception("No column of the new table gets a value from the old table")

        dropped = sorted(old_names - {c['column_name'] for c in new_columns})
        if len(dropped) > 0:
            self.warnings.append(f"Columns which don't exist in the new table are dropped: {', '.join(dropped)}")


    def continues_old_counter(self, name: str) -> bool:
        """The values of the identity column are copied unchanged from an identity column of the old table"""

        return name in self.identity_columns and name.upper() not in self.configured and is_identity(self.old_columns[name])


    def check_identity_columns(self) -> None:
        """Raises an exception if an identity column of the new table can't be restarted at the cut-over"""

        for name, column in self.new_columns.items():

            if not is_identity(column):
                continue

            if (column.get('identity_cycle') or '').strip().upper() == 'YES':
                raise Db_Deployment_Exception(f"Identity column {name} is defined with CYCLE, which is not supported")

            if self.continues_old_counter(name):
                old, new = get_increment(self.old_columns[name]), get_increment(column)
                if (old < 0) != (new < 0):
                    raise Db_Deployment_Exception(f"Identity column {name}: the increment changes its direction (old table {old}, new table {new}), "
                                                  "so the new table can't continue with the IDs of the old one")


    def get_column_list(self, prefix: str='') -> str:
        return ', '.join(prefix + sql_name(c) for c in self.columns)


    def get_expression_list(self) -> str:
        return ', '.join(self.expressions)
