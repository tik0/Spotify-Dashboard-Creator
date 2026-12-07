# Spotify Artist Dashboards

Use these terms for Spotify albums and Home Assistant dashboards.

## Language

**Album**:
A release in the artist's Spotify Albums category. It has a title, cover and link.
_Avoid_: Playlist, song, single, compilation

**Album edition**:
A distinct release of an album. Examples are standard and deluxe editions.
Different editions can have the same title or episode number.
_Avoid_: Duplicate (for a distinct edition)

**Album collection**:
A versioned JSON file containing source metadata and complete Spotify album
response objects. It is the shared input contract for creator tools.
_Avoid_: Dashboard, normalized-only export

**Episode number**:
The number of a story in an audio-drama series. It is not a release date.
_Avoid_: Track number, release date

**Artist dashboard**:
A Home Assistant dashboard presenting the albums of one Spotify artist as linked cover artwork.
_Avoid_: Playlist

**Dashboard creator**:
A tool that reads an album collection and produces a dashboard file without
calling Spotify.
_Avoid_: Getter

**Market-available album**:
An album available in the selected Spotify market.
At least one track is available. Other tracks can be unavailable.
The app checks album availability, not complete track playability.
_Avoid_: Complete market-playable album

**Unfiltered catalogue**:
An artist's album list with no Spotify market selected.
Inclusion does not show that the album is playable in a specific country.
_Avoid_: Globally playable catalogue

**Spotify market**:
The country used by Spotify to check playability. It does not select language.
_Avoid_: Language, display locale
