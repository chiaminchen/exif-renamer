from exif_renamer import main


def test_main_prints_greeting(capsys):
    main()

    assert capsys.readouterr().out == "Hello from exif-renamer!\n"
