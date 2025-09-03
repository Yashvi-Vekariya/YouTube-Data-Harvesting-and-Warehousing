import datetime
import os
from typing import Dict, List, Optional, Any
import logging

# Modern imports
import google.api_core.exceptions
from googleapiclient.discovery import build
from googleapiclient.errors import HttpError
import pandas as pd
import psycopg2
from psycopg2 import sql
import pymongo
from pymongo.errors import ConnectionFailure, OperationFailure
import plotly.express as px
import plotly.graph_objects as go
import streamlit as st
from streamlit_option_menu import option_menu
import extra_streamlit_components as stx

# Configure logging
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

# Set pandas options
pd.set_option('display.max_rows', None)
pd.set_option('display.max_columns', None)


def streamlit_config():
    """Configure Streamlit page settings and styling."""
    st.set_page_config(
        page_title='YouTube Data Harvesting and Warehousing',
        page_icon='📊', 
        layout="wide",
        initial_sidebar_state="expanded"
    )

    # Custom CSS for better styling
    page_style = """
    <style>
    [data-testid="stHeader"] {
        background: rgba(0,0,0,0);
    }
    
    .main-title {
        text-align: center;
        color: #FF0000;
        font-size: 2.5rem;
        font-weight: bold;
        margin-bottom: 2rem;
    }
    
    .stSelectbox > div > div > div {
        background-color: #f0f2f6;
    }
    </style>
    """
    st.markdown(page_style, unsafe_allow_html=True)
    st.markdown('<h1 class="main-title">YouTube Data Harvesting and Warehousing</h1>', 
                unsafe_allow_html=True)


class YouTubeDataExtractor:
    """Class to handle YouTube API data extraction."""
    
    def __init__(self, api_key: str):
        self.api_key = api_key
        self.youtube = None
        self._build_service()
    
    def _build_service(self):
        """Build YouTube API service."""
        try:
            self.youtube = build('youtube', 'v3', developerKey=self.api_key)
        except Exception as e:
            logger.error(f"Failed to build YouTube service: {e}")
            raise
    
    def get_channel_data(self, channel_id: str) -> Dict[str, Any]:
        """Extract channel information."""
        try:
            request = self.youtube.channels().list(
                part='contentDetails,snippet,statistics,status',
                id=channel_id
            )
            response = request.execute()
            
            if not response.get('items'):
                raise ValueError(f"No channel found with ID: {channel_id}")
            
            item = response['items'][0]
            return {
                'channel_name': item['snippet']['title'],
                'channel_id': item['id'],
                'subscription_count': int(item['statistics'].get('subscriberCount', 0)),
                'channel_views': int(item['statistics'].get('viewCount', 0)),
                'channel_description': item['snippet'].get('description', ''),
                'upload_id': item['contentDetails']['relatedPlaylists']['uploads'],
                'country': item['snippet'].get('country', 'Not Available')
            }
        except HttpError as e:
            logger.error(f"HTTP error in get_channel_data: {e}")
            raise
        except Exception as e:
            logger.error(f"Error in get_channel_data: {e}")
            raise
    
    def get_playlist_data(self, channel_id: str, upload_id: str) -> List[Dict[str, Any]]:
        """Extract playlist information."""
        playlists = []
        next_page_token = None
        
        try:
            while True:
                request = self.youtube.playlists().list(
                    part="snippet,contentDetails,status",
                    channelId=channel_id,
                    maxResults=50,
                    pageToken=next_page_token
                )
                response = request.execute()
                
                for item in response.get('items', []):
                    playlists.append({
                        'playlist_id': item['id'],
                        'playlist_name': item['snippet']['title'],
                        'channel_id': channel_id,
                        'upload_id': upload_id
                    })
                
                next_page_token = response.get('nextPageToken')
                if not next_page_token:
                    break
                    
        except HttpError as e:
            logger.error(f"HTTP error in get_playlist_data: {e}")
            raise
            
        return playlists
    
    def get_video_ids(self, upload_id: str) -> List[str]:
        """Extract video IDs from upload playlist."""
        video_ids = []
        next_page_token = None
        
        try:
            while True:
                request = self.youtube.playlistItems().list(
                    part='contentDetails',
                    playlistId=upload_id,
                    maxResults=50,
                    pageToken=next_page_token
                )
                response = request.execute()
                
                for item in response.get('items', []):
                    video_ids.append(item['contentDetails']['videoId'])
                
                next_page_token = response.get('nextPageToken')
                if not next_page_token:
                    break
                    
        except HttpError as e:
            logger.error(f"HTTP error in get_video_ids: {e}")
            raise
            
        return video_ids
    
    def get_video_data(self, video_id: str, upload_id: str) -> Dict[str, Any]:
        """Extract individual video information."""
        try:
            request = self.youtube.videos().list(
                part='contentDetails,snippet,statistics',
                id=video_id
            )
            response = request.execute()
            
            if not response.get('items'):
                return None
                
            item = response['items'][0]
            
            # Convert duration
            duration_str = item['contentDetails']['duration']
            duration = self._convert_duration(duration_str)
            
            return {
                'video_id': item['id'],
                'video_name': item['snippet']['title'],
                'video_description': item['snippet'].get('description', ''),
                'upload_id': upload_id,
                'tags': item['snippet'].get('tags', []),
                'published_date': item['snippet']['publishedAt'][:10],
                'published_time': item['snippet']['publishedAt'][11:19],
                'view_count': int(item['statistics'].get('viewCount', 0)),
                'like_count': int(item['statistics'].get('likeCount', 0)),
                'favourite_count': int(item['statistics'].get('favoriteCount', 0)),
                'comment_count': int(item['statistics'].get('commentCount', 0)),
                'duration': duration,
                'thumbnail': item['snippet']['thumbnails']['default']['url'],
                'caption_status': 'Available' if item['contentDetails']['caption'] == 'true' else 'Not Available'
            }
        except HttpError as e:
            logger.error(f"HTTP error in get_video_data: {e}")
            return None
    
    def get_comments(self, video_id: str) -> List[Dict[str, Any]]:
        """Extract comments for a video."""
        comments = []
        
        try:
            request = self.youtube.commentThreads().list(
                part='snippet',
                videoId=video_id,
                maxResults=100,
                order='relevance'
            )
            response = request.execute()
            
            for item in response.get('items', []):
                comment_data = item['snippet']['topLevelComment']['snippet']
                comments.append({
                    'comment_id': item['id'],
                    'comment_text': comment_data['textDisplay'],
                    'comment_author': comment_data['authorDisplayName'],
                    'comment_published_date': comment_data['publishedAt'][:10],
                    'comment_published_time': comment_data['publishedAt'][11:19],
                    'video_id': video_id
                })
                
        except HttpError as e:
            if 'commentsDisabled' in str(e) or 'disabled comments' in str(e):
                logger.info(f"Comments disabled for video: {video_id}")
            else:
                logger.error(f"HTTP error in get_comments: {e}")
        except Exception as e:
            logger.error(f"Error in get_comments: {e}")
            
        return comments
    
    @staticmethod
    def _convert_duration(duration: str) -> str:
        """Convert ISO 8601 duration to HH:MM:SS format."""
        try:
            duration_td = pd.Timedelta(duration)
            total_seconds = int(duration_td.total_seconds())
            hours = total_seconds // 3600
            minutes = (total_seconds % 3600) // 60
            seconds = total_seconds % 60
            return f"{hours:02d}:{minutes:02d}:{seconds:02d}"
        except Exception:
            return "00:00:00"
    
    def extract_channel_data(self, channel_id: str, sample_only: bool = False) -> Dict[str, Any]:
        """Main method to extract all channel data."""
        try:
            # Get channel info
            channel = self.get_channel_data(channel_id)
            upload_id = channel['upload_id']
            
            # Get playlists
            playlists = self.get_playlist_data(channel_id, upload_id)
            
            # Get video IDs
            video_ids = self.get_video_ids(upload_id)
            
            if sample_only and len(video_ids) > 5:
                video_ids = video_ids[:5]
            
            # Get videos and comments
            videos = []
            comments = []
            
            progress_bar = st.progress(0)
            status_text = st.empty()
            
            for i, video_id in enumerate(video_ids):
                progress = (i + 1) / len(video_ids)
                progress_bar.progress(progress)
                status_text.text(f"Processing video {i+1} of {len(video_ids)}")
                
                video_data = self.get_video_data(video_id, upload_id)
                if video_data:
                    videos.append(video_data)
                    
                    # Get comments
                    video_comments = self.get_comments(video_id)
                    comments.extend(video_comments)
            
            progress_bar.empty()
            status_text.empty()
            
            return {
                'channel': channel,
                'playlists': playlists,
                'videos': videos,
                'comments': comments
            }
            
        except Exception as e:
            logger.error(f"Error in extract_channel_data: {e}")
            raise


class MongoDBHandler:
    """Class to handle MongoDB operations."""
    
    def __init__(self, connection_string: str):
        self.connection_string = connection_string
        self.client = None
        self._connect()
    
    def _connect(self):
        """Establish MongoDB connection."""
        try:
            self.client = pymongo.MongoClient(self.connection_string, serverSelectionTimeoutMS=5000)
            # Test connection
            self.client.admin.command('ping')
        except ConnectionFailure as e:
            logger.error(f"MongoDB connection failed: {e}")
            raise
    
    def store_data(self, database_name: str, collection_name: str, data: Dict[str, Any]) -> bool:
        """Store data in MongoDB."""
        try:
            db = self.client[database_name]
            collection = db[collection_name]
            collection.insert_one(data)
            return True
        except OperationFailure as e:
            logger.error(f"MongoDB operation failed: {e}")
            return False
    
    def get_collection_names(self, database_name: str) -> List[str]:
        """Get list of collection names."""
        try:
            db = self.client[database_name]
            return sorted(db.list_collection_names())
        except Exception as e:
            logger.error(f"Error getting collection names: {e}")
            return []
    
    def drop_collection(self, database_name: str, collection_name: str):
        """Drop a collection."""
        try:
            db = self.client[database_name]
            db.drop_collection(collection_name)
        except Exception as e:
            logger.error(f"Error dropping collection: {e}")
    
    def get_data(self, database_name: str, collection_name: str) -> Dict[str, Any]:
        """Retrieve data from collection."""
        try:
            db = self.client[database_name]
            collection = db[collection_name]
            data = collection.find_one({}, {'_id': 0})
            return data if data else {}
        except Exception as e:
            logger.error(f"Error retrieving data: {e}")
            return {}


class PostgreSQLHandler:
    """Class to handle PostgreSQL operations."""
    
    def __init__(self, connection_params: Dict[str, str]):
        self.connection_params = connection_params
        self.connection = None
    
    def connect(self):
        """Establish PostgreSQL connection."""
        try:
            self.connection = psycopg2.connect(**self.connection_params)
            self.connection.autocommit = True
        except psycopg2.Error as e:
            logger.error(f"PostgreSQL connection failed: {e}")
            raise
    
    def close(self):
        """Close PostgreSQL connection."""
        if self.connection:
            self.connection.close()
    
    def create_tables(self):
        """Create necessary tables."""
        try:
            cursor = self.connection.cursor()
            
            # Channel table
            cursor.execute("""
                CREATE TABLE IF NOT EXISTS channel (
                    channel_id VARCHAR(255) PRIMARY KEY,
                    channel_name VARCHAR(255),
                    subscription_count BIGINT,
                    channel_views BIGINT,
                    channel_description TEXT,
                    upload_id VARCHAR(255),
                    country VARCHAR(255)
                )
            """)
            
            # Playlist table
            cursor.execute("""
                CREATE TABLE IF NOT EXISTS playlist (
                    playlist_id VARCHAR(255) PRIMARY KEY,
                    playlist_name VARCHAR(255),
                    channel_id VARCHAR(255),
                    upload_id VARCHAR(255),
                    FOREIGN KEY (channel_id) REFERENCES channel(channel_id)
                )
            """)
            
            # Video table
            cursor.execute("""
                CREATE TABLE IF NOT EXISTS video (
                    video_id VARCHAR(255) PRIMARY KEY,
                    video_name VARCHAR(255),
                    video_description TEXT,
                    upload_id VARCHAR(255),
                    tags TEXT,
                    published_date DATE,
                    published_time TIME,
                    view_count BIGINT,
                    like_count BIGINT,
                    favourite_count BIGINT,
                    comment_count BIGINT,
                    duration TIME,
                    thumbnail VARCHAR(500),
                    caption_status VARCHAR(255)
                )
            """)
            
            # Comment table
            cursor.execute("""
                CREATE TABLE IF NOT EXISTS comment (
                    comment_id VARCHAR(255) PRIMARY KEY,
                    comment_text TEXT,
                    comment_author VARCHAR(255),
                    comment_published_date DATE,
                    comment_published_time TIME,
                    video_id VARCHAR(255),
                    FOREIGN KEY (video_id) REFERENCES video(video_id)
                )
            """)
            
            cursor.close()
            
        except psycopg2.Error as e:
            logger.error(f"Error creating tables: {e}")
            raise
    
    def insert_data(self, data: Dict[str, Any]):
        """Insert data into PostgreSQL tables."""
        try:
            cursor = self.connection.cursor()
            
            # Insert channel data
            channel = data['channel']
            cursor.execute("""
                INSERT INTO channel (channel_id, channel_name, subscription_count, 
                                   channel_views, channel_description, upload_id, country)
                VALUES (%s, %s, %s, %s, %s, %s, %s)
                ON CONFLICT (channel_id) DO UPDATE SET
                channel_name = EXCLUDED.channel_name,
                subscription_count = EXCLUDED.subscription_count,
                channel_views = EXCLUDED.channel_views,
                channel_description = EXCLUDED.channel_description,
                upload_id = EXCLUDED.upload_id,
                country = EXCLUDED.country
            """, (
                channel['channel_id'], channel['channel_name'], 
                channel['subscription_count'], channel['channel_views'],
                channel['channel_description'], channel['upload_id'], 
                channel['country']
            ))
            
            # Insert playlist data
            for playlist in data['playlists']:
                cursor.execute("""
                    INSERT INTO playlist (playlist_id, playlist_name, channel_id, upload_id)
                    VALUES (%s, %s, %s, %s)
                    ON CONFLICT (playlist_id) DO UPDATE SET
                    playlist_name = EXCLUDED.playlist_name,
                    channel_id = EXCLUDED.channel_id,
                    upload_id = EXCLUDED.upload_id
                """, (
                    playlist['playlist_id'], playlist['playlist_name'],
                    playlist['channel_id'], playlist['upload_id']
                ))
            
            # Insert video data
            for video in data['videos']:
                cursor.execute("""
                    INSERT INTO video (video_id, video_name, video_description, upload_id,
                                     tags, published_date, published_time, view_count,
                                     like_count, favourite_count, comment_count, duration,
                                     thumbnail, caption_status)
                    VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                    ON CONFLICT (video_id) DO UPDATE SET
                    video_name = EXCLUDED.video_name,
                    video_description = EXCLUDED.video_description,
                    upload_id = EXCLUDED.upload_id,
                    tags = EXCLUDED.tags,
                    published_date = EXCLUDED.published_date,
                    published_time = EXCLUDED.published_time,
                    view_count = EXCLUDED.view_count,
                    like_count = EXCLUDED.like_count,
                    favourite_count = EXCLUDED.favourite_count,
                    comment_count = EXCLUDED.comment_count,
                    duration = EXCLUDED.duration,
                    thumbnail = EXCLUDED.thumbnail,
                    caption_status = EXCLUDED.caption_status
                """, (
                    video['video_id'], video['video_name'], video['video_description'],
                    video['upload_id'], str(video['tags']), video['published_date'],
                    video['published_time'], video['view_count'], video['like_count'],
                    video['favourite_count'], video['comment_count'], video['duration'],
                    video['thumbnail'], video['caption_status']
                ))
            
            # Insert comment data
            for comment in data['comments']:
                cursor.execute("""
                    INSERT INTO comment (comment_id, comment_text, comment_author,
                                       comment_published_date, comment_published_time, video_id)
                    VALUES (%s, %s, %s, %s, %s, %s)
                    ON CONFLICT (comment_id) DO UPDATE SET
                    comment_text = EXCLUDED.comment_text,
                    comment_author = EXCLUDED.comment_author,
                    comment_published_date = EXCLUDED.comment_published_date,
                    comment_published_time = EXCLUDED.comment_published_time,
                    video_id = EXCLUDED.video_id
                """, (
                    comment['comment_id'], comment['comment_text'], 
                    comment['comment_author'], comment['comment_published_date'],
                    comment['comment_published_time'], comment['video_id']
                ))
            
            cursor.close()
            
        except psycopg2.Error as e:
            logger.error(f"Error inserting data: {e}")
            raise
    
    def execute_query(self, query: str) -> List[tuple]:
        """Execute a SELECT query and return results."""
        try:
            cursor = self.connection.cursor()
            cursor.execute(query)
            results = cursor.fetchall()
            cursor.close()
            return results
        except psycopg2.Error as e:
            logger.error(f"Error executing query: {e}")
            return []


class DataAnalyzer:
    """Class for data analysis and visualization."""
    
    def __init__(self, db_handler: PostgreSQLHandler):
        self.db = db_handler
    
    def get_channel_stats(self) -> pd.DataFrame:
        """Get channel statistics."""
        query = """
            SELECT channel_name, subscription_count, channel_views
            FROM channel
            ORDER BY subscription_count DESC
        """
        results = self.db.execute_query(query)
        return pd.DataFrame(results, columns=['Channel Name', 'Subscribers', 'Views'])
    
    def get_video_stats(self) -> pd.DataFrame:
        """Get video statistics."""
        query = """
            SELECT v.video_name, v.view_count, v.like_count, c.channel_name
            FROM video v
            JOIN channel c ON c.upload_id = v.upload_id
            ORDER BY v.view_count DESC
            LIMIT 20
        """
        results = self.db.execute_query(query)
        return pd.DataFrame(results, columns=['Video Name', 'Views', 'Likes', 'Channel'])
    
    def create_visualizations(self):
        """Create various data visualizations."""
        # Channel stats
        channel_df = self.get_channel_stats()
        if not channel_df.empty:
            col1, col2 = st.columns(2)
            
            with col1:
                fig1 = px.bar(channel_df.head(10), 
                             x='Subscribers', y='Channel Name',
                             title='Top 10 Channels by Subscribers')
                st.plotly_chart(fig1, use_container_width=True)
            
            with col2:
                fig2 = px.pie(channel_df.head(10), 
                             values='Views', names='Channel Name',
                             title='Channel Views Distribution')
                st.plotly_chart(fig2, use_container_width=True)
        
        # Video stats
        video_df = self.get_video_stats()
        if not video_df.empty:
            fig3 = px.scatter(video_df, x='Views', y='Likes', 
                             hover_data=['Video Name', 'Channel'],
                             title='Video Views vs Likes')
            st.plotly_chart(fig3, use_container_width=True)


def main():
    """Main application function."""
    streamlit_config()
    
    # Initialize session state
    if 'extracted_data' not in st.session_state:
        st.session_state.extracted_data = None
    
    # Sidebar configuration
    with st.sidebar:
        st.image("https://raw.githubusercontent.com/gopiashokan/Youtube-Data-Harvesting-and-Warehousing/main/youtube_banner.JPG", 
                use_column_width=True)
        
        option = option_menu(
            menu_title='',
            options=[
                'Data Extraction', 
                'MongoDB Storage', 
                'SQL Migration', 
                'Data Analysis', 
                'SQL Queries',
                'Exit'
            ],
            icons=[
                'youtube', 
                'database-add', 
                'database-fill-check', 
                'bar-chart', 
                'search',
                'power'
            ]
        )
    
    # Configuration section
    with st.expander("⚙️ Configuration", expanded=False):
        col1, col2 = st.columns(2)
        with col1:
            youtube_api_key = st.text_input("YouTube API Key", type="password")
            mongo_uri = st.text_input("MongoDB URI", 
                                    value="mongodb://localhost:27017/",
                                    type="password")
        with col2:
            postgres_config = {
                'host': st.text_input("PostgreSQL Host", value="localhost"),
                'database': st.text_input("Database Name", value="youtube"),
                'user': st.text_input("Username", value="postgres"),
                'password': st.text_input("Password", type="password")
            }
    
    # Main application logic
    if option == 'Data Extraction':
        st.header("🎥 YouTube Data Extraction")
        
        if not youtube_api_key:
            st.warning("Please enter your YouTube API key in the configuration section.")
            return
        
        channel_id = st.text_input("Enter YouTube Channel ID:")
        
        col1, col2 = st.columns(2)
        with col1:
            extract_sample = st.checkbox("Extract sample data only (5 videos)")
        with col2:
            extract_button = st.button("🚀 Extract Data", type="primary")
        
        if extract_button and channel_id:
            try:
                with st.spinner("Extracting data from YouTube..."):
                    extractor = YouTubeDataExtractor(youtube_api_key)
                    data = extractor.extract_channel_data(channel_id, extract_sample)
                    st.session_state.extracted_data = data
                
                st.success("✅ Data extraction completed!")
                
                # Display summary
                st.subheader("📊 Extraction Summary")
                col1, col2, col3, col4 = st.columns(4)
                with col1:
                    st.metric("Channel", data['channel']['channel_name'])
                with col2:
                    st.metric("Videos", len(data['videos']))
                with col3:
                    st.metric("Playlists", len(data['playlists']))
                with col4:
                    st.metric("Comments", len(data['comments']))
                
                # Display sample data
                with st.expander("🔍 Sample Data Preview"):
                    st.json(data, expanded=False)
                    
            except Exception as e:
                st.error(f"❌ Error during extraction: {str(e)}")
    
    elif option == 'MongoDB Storage':
        st.header("🗄️ MongoDB Storage")
        
        if not st.session_state.extracted_data:
            st.warning("No data available. Please extract data first.")
            return
        
        if not mongo_uri:
            st.warning("Please enter MongoDB URI in the configuration section.")
            return
        
        database_name = st.text_input("Database Name", value="youtube_data")
        
        if st.button("💾 Store to MongoDB", type="primary"):
            try:
                with st.spinner("Storing data to MongoDB..."):
                    mongo_handler = MongoDBHandler(mongo_uri)
                    channel_name = st.session_state.extracted_data['channel']['channel_name']
                    
                    success = mongo_handler.store_data(
                        database_name, 
                        channel_name, 
                        st.session_state.extracted_data
                    )
                
                if success:
                    st.success("✅ Data stored successfully in MongoDB!")
                    st.balloons()
                else:
                    st.error("❌ Failed to store data in MongoDB")
                    
            except Exception as e:
                st.error(f"❌ Error: {str(e)}")
    
    elif option == 'SQL Migration':
        st.header("🔄 SQL Migration")
        
        if not all([postgres_config['host'], postgres_config['database'], 
                   postgres_config['user'], postgres_config['password']]):
            st.warning("Please configure PostgreSQL connection in the configuration section.")
            return
        
        if not st.session_state.extracted_data:
            st.warning("No data available. Please extract data first.")
            return
        
        if st.button("🚀 Migrate to PostgreSQL", type="primary"):
            try:
                with st.spinner("Migrating data to PostgreSQL..."):
                    pg_handler = PostgreSQLHandler(postgres_config)
                    pg_handler.connect()
                    pg_handler.create_tables()
                    pg_handler.insert_data(st.session_state.extracted_data)
                    pg_handler.close()
                
                st.success("✅ Data migrated successfully to PostgreSQL!")
                st.balloons()
                
            except Exception as e:
                st.error(f"❌ Error: {str(e)}")
    
    elif option == 'Data Analysis':
        st.header("📊 Data Analysis")
        
        if not all([postgres_config['host'], postgres_config['database'], 
                   postgres_config['user'], postgres_config['password']]):
            st.warning("Please configure PostgreSQL connection.")
            return
        
        try:
            pg_handler = PostgreSQLHandler(postgres_config)
            pg_handler.connect()
            
            analyzer = DataAnalyzer(pg_handler)
            analyzer.create_visualizations()
            
            pg_handler.close()
            
        except Exception as e:
            st.error(f"❌ Error: {str(e)}")
    
    elif option == 'SQL Queries':
        st.header("🔍 SQL Queries")
        
        if not all([postgres_config['host'], postgres_config['database'], 
                   postgres_config['user'], postgres_config['password']]):
            st.warning("Please configure PostgreSQL connection.")
            return
        
        # Predefined queries
        queries = {
            "Top 10 Most Viewed Videos": """
                SELECT v.video_name, v.view_count, c.channel_name
                FROM video v
                JOIN channel c ON c.upload_id = v.upload_id
                ORDER BY v.view_count DESC
                LIMIT 10
            """,
            "Channels with Most Videos": """
                SELECT c.channel_name, COUNT(v.video_id) as video_count
                FROM channel c
                JOIN video v ON c.upload_id = v.upload_id
                GROUP BY c.channel_id, c.channel_name
                ORDER BY video_count DESC
            """,
            "Videos Published in 2023": """
                SELECT v.video_name, v.published_date, c.channel_name
                FROM video v
                JOIN channel c ON c.upload_id = v.upload_id
                WHERE EXTRACT(YEAR FROM v.published_date) = 2023
                ORDER BY v.published_date DESC
            """
        }
        
        selected_query = st.selectbox("Select a predefined query:", list(queries.keys()))
        
        if st.button("🎯 Execute Query"):
            try:
                pg_handler = PostgreSQLHandler(postgres_config)
                pg_handler.connect()
                
                results = pg_handler.execute_query(queries[selected_query])
                if results:
                    # Create DataFrame for better display
                    df = pd.DataFrame(results)
                    st.dataframe(df, use_container_width=True)
                else:
                    st.info("No results found for this query.")
                
                pg_handler.close()
                
            except Exception as e:
                st.error(f"Error executing query: {str(e)}")
        
        # Custom query section
        st.subheader("Custom Query")
        custom_query = st.text_area("Enter your SQL query:", height=100)
        
        if st.button("Execute Custom Query") and custom_query:
            try:
                pg_handler = PostgreSQLHandler(postgres_config)
                pg_handler.connect()
                
                results = pg_handler.execute_query(custom_query)
                if results:
                    df = pd.DataFrame(results)
                    st.dataframe(df, use_container_width=True)
                else:
                    st.info("Query executed successfully. No results to display.")
                
                pg_handler.close()
                
            except Exception as e:
                st.error(f"Error executing custom query: {str(e)}")
    
    elif option == 'Exit':
        st.header("Thank You!")
        st.write("Thank you for using the YouTube Data Harvesting application.")
        st.balloons()


if __name__ == "__main__":
    main()