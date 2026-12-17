/mnt/new_data/web_apps

This folder holds the web apps that run on this machine: one folder for each
app. Each app's folder is owned by that app's own account or by root, and no
app's account can write in another app's folder, so that one app cannot change
another. A new app gets a folder of its own, and a line below.

The folder itself is root's, mode 755.

Folder     What it is
nzgd_map   The NZGD map, https://quakecoresoft.canterbury.ac.nz/nzgd
           Repository: https://github.com/ucgmsim/geotech_data_explorer
           Unit: nzgd_map.service, under the account nzgd_map, port 7777
           How to look after it: docker/mantle/README.md in its repository
