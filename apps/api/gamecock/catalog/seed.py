from gamecock.catalog.database import make_engine
from gamecock.catalog.files import FileCatalogRepository
from gamecock.catalog.postgres import PostgresCatalogRepository
from gamecock.settings import Settings


def main() -> None:
    settings = Settings.from_env()
    source = FileCatalogRepository(settings.catalog_dir)
    catalogs = []
    for year in source.list_years():
        catalog = source.get_catalog(year)
        if catalog is None:
            raise FileNotFoundError(f"Catalog year disappeared while seeding: {year}")
        catalogs.append(catalog)

    engine = make_engine(settings)
    try:
        PostgresCatalogRepository(engine).seed(catalogs)
    finally:
        engine.dispose()


if __name__ == "__main__":
    main()
