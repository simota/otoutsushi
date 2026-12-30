use std::{
    fs, io,
    path::{Path, PathBuf},
};

const RENAMED_FOLDERS: [(&str, &str); 3] = [
    (
        "WebKit/com.audio2tab.studio",
        "WebKit/com.otoutsushi.studio",
    ),
    ("WebKit/audio2tab", "WebKit/otoutsushi"),
    (
        "Application Support/com.audio2tab.studio",
        "Application Support/com.otoutsushi.studio",
    ),
];

pub fn adopt_data_from_before_rename() -> io::Result<()> {
    let home = std::env::var_os("HOME").ok_or(io::ErrorKind::NotFound)?;
    adopt_in(&PathBuf::from(home).join("Library"))
}

fn adopt_in(library: &Path) -> io::Result<()> {
    for (old, new) in RENAMED_FOLDERS {
        let (old, new) = (library.join(old), library.join(new));
        if old.try_exists()? && !new.try_exists()? {
            fs::rename(old, new)?;
        }
    }
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;

    fn library(name: &str) -> PathBuf {
        let path = std::env::temp_dir().join(format!("otoutsushi-{name}-{}", std::process::id()));
        fs::create_dir_all(&path).unwrap();
        path
    }

    fn write(path: PathBuf, text: &str) {
        fs::create_dir_all(path.parent().unwrap()).unwrap();
        fs::write(path, text).unwrap();
    }

    #[test]
    fn songs_and_web_storage_move_once() {
        let library = library("move");
        let song = "projects/a/project.json";
        write(
            library
                .join("Application Support/com.audio2tab.studio")
                .join(song),
            "song",
        );
        write(
            library.join("WebKit/com.audio2tab.studio/WebsiteData/db"),
            "db",
        );
        adopt_in(&library).unwrap();
        adopt_in(&library).unwrap();
        let moved = library.join("Application Support/com.otoutsushi.studio");
        assert_eq!(fs::read_to_string(moved.join(song)).unwrap(), "song");
        assert_eq!(
            fs::read_to_string(library.join("WebKit/com.otoutsushi.studio/WebsiteData/db"))
                .unwrap(),
            "db"
        );
        assert!(!library
            .join("Application Support/com.audio2tab.studio")
            .exists());
        fs::remove_dir_all(library).unwrap();
    }

    #[test]
    fn data_already_under_the_new_name_is_kept() {
        let library = library("keep");
        let old = library.join("Application Support/com.audio2tab.studio/a");
        let new = library.join("Application Support/com.otoutsushi.studio/a");
        write(old.clone(), "old");
        write(new.clone(), "new");
        adopt_in(&library).unwrap();
        assert_eq!(fs::read_to_string(old).unwrap(), "old");
        assert_eq!(fs::read_to_string(new).unwrap(), "new");
        fs::remove_dir_all(library).unwrap();
    }

    #[test]
    fn a_first_start_has_nothing_to_move() {
        let library = library("empty");
        adopt_in(&library).unwrap();
        assert_eq!(fs::read_dir(&library).unwrap().count(), 0);
        fs::remove_dir_all(library).unwrap();
    }
}
