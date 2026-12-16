"""
Start the geotech_data_explorer Flask app.
"""

import geotech_data_explorer  # module containing the Flask geotech_data_explorer

app = geotech_data_explorer.create_app()

if __name__ == "__main__":
    app.run()
