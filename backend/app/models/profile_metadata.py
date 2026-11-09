from collections.abc import Mapping, Sequence

from sqlalchemy import ForeignKeyConstraint, MetaData, Table
from sqlalchemy.orm import registry

from .models import Base as LegacyBase


def new_registry() -> tuple[registry, type]:
    model_registry = registry()
    return model_registry, model_registry.generate_base()


def copy_tables(
    metadata: MetaData,
    table_names: Sequence[str],
    *,
    renames: Mapping[str, str] | None = None,
) -> dict[str, Table]:
    renames = renames or {}
    copied = {}
    for source_name in table_names:
        target_name = renames.get(source_name, source_name)
        copied[source_name] = LegacyBase.metadata.tables[source_name].to_metadata(
            metadata,
            name=target_name,
        )
    return copied


def localize_foreign_keys(
    metadata: MetaData,
    table_map: Mapping[str, Table],
    *,
    target_table_map: Mapping[str, str],
) -> None:
    owned_tables = set(metadata.tables)
    for table in table_map.values():
        remapped = False
        for constraint in list(table.foreign_key_constraints):
            references = []
            changed = False
            for element in constraint.elements:
                target_parts = element.target_fullname.split(".")
                if len(target_parts) < 2:
                    raise ValueError(
                        f"Unsupported foreign-key target {element.target_fullname!r}"
                    )
                target_table = target_parts[-2]
                target_column = target_parts[-1]
                mapped_table = target_table_map.get(target_table, target_table)
                if mapped_table != target_table:
                    changed = True
                elif mapped_table not in owned_tables:
                    raise ValueError(
                        f"{table.name}.{element.parent.name} references "
                        f"unowned table {target_table!r}"
                    )
                references.append(f"{mapped_table}.{target_column}")

            if not changed:
                continue

            local_columns = [element.parent.name for element in constraint.elements]
            table.constraints.remove(constraint)
            for element in constraint.elements:
                table.c[element.parent.name].foreign_keys.discard(element)

            table.append_constraint(
                ForeignKeyConstraint(
                    local_columns,
                    references,
                    name=constraint.name,
                    onupdate=constraint.onupdate,
                    ondelete=constraint.ondelete,
                    deferrable=constraint.deferrable,
                    initially=constraint.initially,
                    use_alter=constraint.use_alter,
                    match=constraint.match,
                    **dict(constraint.dialect_kwargs),
                )
            )
            remapped = True
        if remapped:
            table.__dict__["foreign_keys"] = {
                foreign_key
                for column in table.columns
                for foreign_key in column.foreign_keys
            }

    for table in metadata.tables.values():
        for constraint in table.foreign_key_constraints:
            for element in constraint.elements:
                target_table = element.target_fullname.split(".")[-2]
                if target_table not in owned_tables:
                    raise ValueError(
                        f"{table.name}.{element.parent.name} has an unresolved "
                        f"foreign key to {element.target_fullname!r}"
                    )
